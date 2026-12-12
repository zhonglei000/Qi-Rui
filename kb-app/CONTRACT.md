# ops-kb 初稿契约（v0.1 draft）

> 三个并行开发的子任务共用此契约。**任何实现都不得偏离本文件**；如需变更，先改本文件再改代码。

## 0. 运行环境（已核实，不要假设）
- 开发机（当前）：Rocky 9.4，node 24 可用（仅用于语法检查），python3.9。
- 部署目标：阿里云跳板机 `jumpbox`（203.0.113.10），Rocky 9.7，2 vCPU，**1608MB 内存**，无 node，python 3.9 + sqlite 3.34（FTS5 可用），nginx 已占 80/81/443/8080/28080/29999，8443 空闲。
- **硬约束：Python 3.9 标准库，零第三方依赖，零构建，零 npm。**

## 1. 目录布局（开发机 `/root/date/kb-app/`）
```
kb-app/
├── CONTRACT.md          # 本文件（调度者维护，勿改）
├── server/              # 任务 S1
│   ├── main.py          # 入口：HTTP server + 路由 + 静态文件
│   ├── store.py         # vault 读写（front-matter 解析/序列化、原子写、列表）
│   └── api.py           # /api/* 处理器
├── parse/               # 任务 S2
│   ├── __init__.py
│   ├── prompt.py        # 提示符统计学习
│   ├── transcript.py    # 转录 → session.json
│   └── review.py        # session.json → 复盘草稿（规则版，无 AI）
├── static/              # 任务 S3
│   ├── index.html
│   ├── app.js
│   └── style.css
└── tests/
    ├── fixtures/*.txt   # 真实感转录样例（S2 产出）
    ├── test_parse.py    # S2
    └── test_store.py    # S1
```

## 2. vault 数据布局（部署时 /srv/kb-vault）
```
/srv/kb-vault/
├── 00-inbox/                    # scratch
├── 10-incidents/<YYYY>/<MM>/    # incident
├── 20-problems/
├── 30-changes/<YYYY>/<MM>/
├── 40-runbooks/
├── 50-guides/
├── 90-systems/
└── 99-attachments/
```
文件名 = `<id>.md`，`id` 形如 `2026-11-04-etcd-slow-fsync`（日期 + 小写短横线 slug）。

## 3. 条目 front-matter（解析器只支持这个 YAML 子集）
```yaml
---
id: 2026-11-04-etcd-slow-fsync
type: incident          # scratch|incident|problem|change|runbook|guide
title: etcd 慢 fsync 导致 apiserver 5xx
date: 2026-11-04
updated: 2026-11-04
status: closed          # 见 §3.1
impact: 订单接口 5xx 约 4 分钟
systems: [etcd, k8s-prod]
tags: [慢查询, 磁盘]
related: []
---
正文 Markdown……
```
### 3.1 status 枚举
- incident: open | mitigated | closed
- problem: open | known-error | fixed
- change: planned | done | rolled-back
- runbook: draft | verified | deprecated
- guide: draft | active | archived
- command: draft | verified | deprecated
- scratch: （无 status 要求）
- 写入校验（v16，2026-12-06）：`PUT /api/entry/<id>` 在**写盘前**按「patch 合并后的最终 type + 最终 status」校验，
  非法即 400 且**完全不落盘**（文件字节不变，后续 GET 仍是旧值）：
  `{"error":"非法状态值","detail":"允许: draft, verified, deprecated","field":"status"}`（风格同 §4.17 的 `未知 risk`）。
  - 只改 status 不改 type、或同时改 type 与 status，都按合并后的最终 type 取枚举（不能只看旧 type）；
  - 空串（含 `null` → 空串）表示「清空」，任何 type 都放行，清空语义不变；
  - type 不在上表（如 scratch / system）时只接受空串，非空值一律 400。

### 3.2 规则
- 必填：`id,type,title,date,updated`；`systems/tags/related` 必须是字符串数组（可为空）。
- **未知字段原样保留**（往返不得丢字段）；解析失败不得静默丢弃文件。
- 文件编码 UTF-8，换行 `\n`；写盘用 `tmp → fsync → rename`。

## 4. HTTP 接口（全部 JSON，UTF-8，`Content-Type: application/json; charset=utf-8`）

鉴权（v16.1，2026-12-06）：**所有方法**（GET/HEAD/POST/PUT/DELETE/PATCH/OPTIONS）共用同一套会话判定 ——
除豁免路径（`/login`、`/api/login`、`/static/*`、`/favicon.ico`、`/api/wechat/ingest` 走 `X-KB-Token`）外，
请求必须带 `kb_session` cookie；未登录时 `/api/*` 返回 `401 {"error":"未登录"}`，其余路径 302 到 `/login`。
此前只有 GET/HEAD/POST 各自检查，PUT/DELETE/PATCH 直接进业务层（匿名可改可删），已修复并由 `tests/test_auth_methods.py` 回归。

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| GET | `/api/health` | – | `{ok:true,rss_mb:number,vault:string,count:number,version:"0.1"}` |
| GET | `/api/entries?limit=50&type=&tag=&q=`（分页见 §4.21：`page`/`page_size`） | – | 旧行为 `{entries:[{id,type,title,date,status,systems:[],tags:[],excerpt,mtime}]}`（按 date 倒序）；分页附加 `total/page/page_size/has_more/body_reads` |
| GET | `/api/entry/<id>` | – | `{id,mtime:int,meta:{...全部 front-matter...},body:string,review:{pending,reason,verified_at,verify_env,verify_version}}`，不存在→404；顶层 mtime 为服务端文件 mtime（秒），供冲突检测的 base_mtime 使用 |
| POST | `/api/entry` | `{type,title,body,meta?}` | `{id}`；缺必填→400 `{error:"...",field:"title"}` |
| PUT | `/api/entry/<id>` | `{meta?,body?,base_mtime?}` | `{ok:true,id}`；`base_mtime` 失配→409 `{error,detail,server_mtime,field}`（§4.21） |

| GET | `/api/entries?limit=50&offset=0&type=&tag=&q=&status=&pinned=` | – | `{entries:[...],total,next_offset}`，全部筛选先于分页，按日期、修改时间和 ID 倒序。最后一页的 `next_offset` 为 `null`。 |
| GET | `/api/entry/<id>` | – | `{id,meta,body,revision,tasks:[{line,text,done}]}`，不存在→404 |
| POST | `/api/entry` | `{type,title,body,meta?}` | `{id,folder,revision}`；缺必填→400 `{error:"...",field:"title"}` |
| PUT | `/api/entry/<id>` | `{meta?,body?,revision?}` | `{ok:true,id,folder,revision}`。写正文必须附上读取时的 `revision`，缺少→428，不匹配→409。 |
| PATCH | `/api/entry/<id>/task` | `{line,done,revision}` | 返回完整条目。按笔记版本和 1 起始行号校验，版本已变或目标不是有效待办→409。 |
| POST | `/api/parse` | `{text:string}` | `{session:{...},review:{...}}`（**不落库**） |
| POST | `/api/import` | `{session:object, title?:string, impact?:string, systems?:[]}` | `{id}`（落为 incident，type=incident, status=closed） |
| POST | `/api/upload` | 原始二进制（图片） | `{path:"99-attachments/2026/11/<sha>.png"}`（初稿可选实现） |

错误统一：`{"error":"人类可读原因","detail":"可选"}` + 对应 4xx/5xx。
静态：`/` → `static/index.html`；`/static/*` → 静态目录；其余未知路径 → 404 JSON。
入口页缓存：`/`、`/login` 由 Python 直出，响应带 `ETag: "<mtime-hex>-<size-hex>"` 与 `Cache-Control: no-cache`，
`If-None-Match` 命中回 **304（无 body）**；nginx `location /` 不得再覆盖成 `no-store`，否则浏览器不存副本、ETag 失效。
`/static/*` 由 nginx 直接出盘（`alias` + `etag on`），同样 `no-cache` + 304。

## 5. session.json 结构（S2 产出，S1/S3 消费）
```json
{
  "session": {"id":"2026-11-04-a1b2", "source":"paste", "started":null, "hosts":["jumpbox","web-01"]},
  "prompt_template": "[<user>@<host> <path>]#",
  "events": [
    {"seq":1,"host":"jumpbox","kind":"cmd","text":"df -h","ts":null},
    {"seq":2,"host":"jumpbox","kind":"out","ref":1,"text":"...","lines":6,"flags":["error_hint"]}
  ],
  "gaps": [{"text":"...","reason":"no_prompt"}]
}
```
- `kind` 仅 `cmd` | `out`；`out.ref` 指向所属 cmd 的 `seq`；`flags` 可选值 `error_hint|long|empty`。
- `ts`：无时间戳时为 `null`，**不得编造**。

## 6. review 结构（S2 规则版产出，S3 展示，S1 存为 incident 正文）
```json
{
  "title": "疑似：磁盘 inode 打满",
  "timeline": [{"seq":1,"host":"jumpbox","text":"df -h → /var 100%"}],
  "phases": [{"kind":"inspect|change","seqs":[1,2,3],"label":"检查磁盘"}],
  "evidence": [{"seq":2,"excerpt":"/dev/vda1 100%","why":"证明磁盘满"}],
  "changes": [{"seq":9,"cmd":"systemctl restart docker"}],
  "unknowns": ["时间未知，按命令顺序还原"],
  "stats": {"cmds":12,"outputs":11,"hosts":2,"gaps":0}
}
```
- `evidence.excerpt` ≤ 300 字符。
- incident 正文由 S1 用固定模板拼装（见 §7）。

## 7. incident 正文模板（/api/import 生成）
```markdown
## 现象
（用户补充，初稿留空行）

## 证据链
- [seq 2] /dev/vda1 100% —— 证明磁盘满
- [seq 5] inode 100% —— 证明是 inode 耗尽

## 时间线
1. [seq 1] jumpbox: df -h → /var 100%
2. ...

## 变更点
- [seq 9] systemctl restart docker

## 未解与下一步
- 时间未知，按命令顺序还原
```

## 8. 资源预算（部署在 1608MB 的机器上）
- 单进程 `ThreadingHTTPServer`，最多 4 线程；**常驻 RSS ≤ 80MB**（`/api/health` 必须返回实测值）。
- 前端总字节 ≤ **6MB**（第三方库必须 vendor 进 static/，仍要求**无 CDN、运行时无构建、离线可用**；当前含 Vditor+Lute 约 4.3MB）。
- 解析 5000 行转录 ≤ 1.5 秒，内存峰值 ≤ 50MB。

## 9. 禁止事项
- 禁 pip / npm 安装；禁网络请求（初稿不做 AI）。
- 禁把用户原有文件写到 /root/date 之外；禁修改 /root/date 下除 `kb-app/` 以外的任何文件。
- 禁在代码里写死绝对路径：vault 路径从环境变量 `KB_VAULT` 读，缺省 `/srv/kb-vault`。

## 5.1 模块接口（S1 ↔ S2 的唯一耦合点）

`parse` 包必须导出两个函数，签名固定：

```python
# parse/transcript.py
def parse_transcript(text: str) -> dict:   # 返回 §5 的 session 对象
...
# parse/review.py
def build_review(session: dict) -> dict:   # 返回 §6 的 review 对象
...
```

S1 在 `/api/parse` 里调用它们；若 ImportError 或抛异常 → 返回 `501 {"error":"parser not ready"}`（不得 500 崩溃）。

### 3.3 补充裁决（调度者）
- `type` 枚举追加 **`system`**（落 `90-systems/`）：系统/组件页需要独立类型，原 §3 枚举遗漏。
- 409/404/400 之外新增错误码不作要求；201 用于创建成功，200 用于更新成功。

## 4.1 删除条目（v3c 新增，2026-11-04 裁决）

用户反馈：**笔记没有删除选项**。裁决：**软删除进回收站，不做硬删**（单人自用也怕手滑）。

```
DELETE /api/entry/<id>
  → 200 {"ok": true, "trashed": "_trash/2026-11-04/2026-11-04-xxx.md"}
  → 404 {"error":"条目不存在","detail":"<id>"}   条目不存在
  → 500 {"error":"删除失败","detail":"..."}        移动失败
```

规则：
- 文件**移动**到 `<vault>/_trash/<YYYY-MM-DD>/<原文件名>`（保留原文件名；同日同名冲突时追加 `-<HHMMSS>`）；
- `_trash/` 不参与 `/api/entries` 列表与搜索；
- 移动必须是原子的（先 `os.replace` 同盘移动；跨盘时才 copy+unlink）；
- 删除后 `GET /api/entry/<id>` 必须返回 404。

## 4.2 公众号文章导入（v4 新增，2026-11-04 裁决）

**实测前提（已复核两次，不要再试第三条路）**：从跳板机服务端直连 `mp.weixin.qq.com/s/<id>`，无论桌面 UA 还是 MicroMessenger 移动 UA，一律 **302 → /mp/wappoc_appmsgcaptcha**，落地页「环境异常，完成验证后即可继续访问」。服务端自动抓取成功率约为 0，因此：**主路径是「浏览器里复制 → 粘贴进来解析」**，服务端抓取只做一次尝试并给出明确指引。

```
POST /api/wechat/preview   {html?: string, url?: string}
  → 200 {title, author, published_at, source, markdown, images_total, images_localized, warnings:[...]}
  → 422 {error, detail, hint}   url 被抓取拦截 / html 里找不到正文

POST /api/wechat/save      {title, author?, published_at?, source?, markdown}
  → 201 {id}    落盘 50-guides/<YYYY>/<MM>/<id>.md，type=guide
```

规则：
- front-matter 必须带 `source`（原文链接，可为空串）与 `origin: wechat:<公众号名>`；`status: active`；`systems: []`；`tags: []`。
- 正文图片必须**本地化**：从 `data-src`（优先）或 `src` 取 `mmbiz.qpic.cn` 链接，下载时带 `Referer: https://mp.weixin.qq.com/`，落到 `99-attachments/<YYYY>/<MM>/<sha256 前 32>.<ext>`，并把 markdown 里的图片地址改写为仓库相对路径。
- 图片限额：单篇 ≤ 40 张、单张 ≤ 5MB、单篇合计 ≤ 60MB；超限的**不阻断保存**，在 `warnings` 里列出未落地的 URL。
- 标题/作者/时间提取：`#activity-name` → `og:title` → 首个 h1；`#js_name` → `var nickname`；`var ct = "<unix 秒>"` → `{%Y-%m-%d}`；都拿不到就留空并在 warnings 说明。
- `preview` 可以落附件（内容寻址、天然去重，孤儿无害）；`save` 只写 md 文件。
## 4.3 附件只读访问（v4 追加）

```
GET /a/99-attachments/<YYYY>/<MM>/<sha>.<ext>
  → 200 字节流（png/jpeg/webp/gif，8KB 流式）
     Cache-Control: public, max-age=86400 ; X-Content-Type-Options: nosniff
  → 403 {"error":"路径不被允许"}   越界 / 穿越 / 非 99-attachments 子树 / 扩展名不在白名单
  → 404 {"error":"附件不存在"}
```

前端把正文里的 `99-attachments/...` 渲染成 `/a/99-attachments/...`。

**日期语义（2026-11-04 裁决）**：date = 收录当天；published_at = 原文发布时间，仅作元数据，不参与排序。

## 4.4 一键入库（v5，2026-11-04 裁决：用户放行 8443 公网）

用户选择：把「复制正文书签」升级成**点一下就入库**。前提是 8443 公网可达（用户自行在阿里云安全组放行）。

```
POST /api/wechat/ingest          # 供浏览器书签跨域调用，豁免 basic auth，只认 token
  Header: X-KB-Token: <token>
  Header: Content-Type: application/json
  Body:   {"url": "https://mp.weixin.qq.com/s/...", "html": "<信封 HTML>"}
  → 201 {"ok":true,"id":"...","title":"...","images_localized":N}
  → 401 {"error":"token 无效"}
  → 413 {"error":"请求体过大","detail":"上限 2MB"}
  → 422 {"error":..., "detail":..., "hint":...}   （与 preview 同一套失败分类）

GET /api/wechat/bookmarklet-info   # 普通接口，受 basic auth 保护；只给登录用户看书签代码用
  → 200 {"base_url":"https://203.0.113.10:8443", "token":"..."}
```

安全约束：
- token 从 `/etc/kb/ingest.token` 读（600，root），**不得出现在日志、不得出现在 /api/entries 等任何非上述接口**；比较用 `hmac.compare_digest`。
- ingest 端点：只接受 `text/html` / `application/json`；body ≤ 2MB；失败一律 4xx；不写 access log 正文。
- CORS 只允许 `Origin: https://mp.weixin.qq.com`；nginx 对这个 location 豁免 basic auth 并处理 OPTIONS。
- ingest 成功后与 `/api/wechat/save` 落盘规则一致（guide + source + origin + 图片本地化）。
## 4.5 全文检索（v6）

```
GET /api/search?q=<词>&type=<可选>&limit=<默认20>
  → 200 {q, took_ms, total, results:[{id,type,title,date,score,snippet,tags,systems}]}
  → 400 {error:"缺少查询词"}   q 为空

POST /api/reindex   → 200 {ok:true, docs:N, ms:M}
```

规则：
- 索引文件 `/var/lib/kb/index.db`（SQLite FTS5），**可随时删除重建**，永不作为事实来源；
- 中文：CJK 逐字切分 + bigram 短语（先 bigram 精确匹配，无结果回退逐字 AND），排序 `bm25 + 标题加权 + 时间衰减`；
- 整句提问（"OceanBase中如果想要创建租户该怎么操作"）在 bigram AND 下必然 0 命中，因此命中不足时再补一轮
  **idf 质量兜底**：按 `log(1+N/(1+df))` 给每个 bigram 加权，候选须命中信息量最高的两个词之一、且覆盖
  ≥50% 的总权重，再与 AND 命中合并交给评分排序；库里一个查询词都没出现过时不走这轮，落回宽匹配；
- 条目保存/删除后**增量更新**索引（失败只记日志，不影响写盘）；
- `snippet` 为命中片段（≤120 字，用 `<mark>` 包裹命中词，**必须转义其余内容**）；
- 索引损坏/缺失时自动重建一次，仍失败则退化为「全量扫目录」并标记 `degraded:true`。

## 4.6 AI 层（v6）

```
GET  /api/ai/status → {enabled, model, base, budget_used_today, budget_limit, key_present}
POST /api/ai/summarize {id} → {ok, tldr:[..], keywords:[..], cause, cites:[..], cached:bool}
POST /api/ai/ask {q, top_k?} → {answer, cites:[{id,seq}], refused:bool, reason?}
```

配置（缺 key 时 enabled=false，端点返回 503 `{"error":"AI 未配置"}`）：
- key：环境变量 `KB_AI_KEY` → 文件 `/etc/kb/ai.token`（600）；
- 端点：`KB_AI_BASE` 默认 `https://api.deepseek.com`；`KB_AI_MODEL` 默认 `deepseek-chat`；
- 预算：一天最多 200 次调用 / 500k token，超限 429 `{"error":"超出今日预算"}`，用量写 `_derived/usage.jsonl`。

硬约束（防幻觉 / 防篡改）：
- **发送前脱敏**：内网 IP、域名、口令串、手机号、工单号 → 占位符；映射存 `_derived/redact.map.json`（600）。
- 单次输入 ≤ 8k 字符；输出 ≤ 512 token；`temperature 0.2`。
- **每条结论必须带 `cites`**（条目 id 或 `id#seq`），无引用的结论整条丢弃。
- 产物只写 `_derived/`，**绝不回写 vault 里的条目**。
## 0.1 代码组织原则（2026-11-05 修正，取代此前的「单文件行数上限」）

**此前我在各任务书里写过「单文件 ≤ 600/700/800/900/1000 行」，这条规则被废除。** 理由：
- 它不是产品要求，也不是本契约的要求（契约从未写过行数限制），只是我给子任务设的护栏；
- 它优化的是数字而不是职责：为了压回行数，出现过把代码写到一行、合并回调、以及**脚本批量删「死代码」时误删了 `sortedEntries` 与 `wireImages` 两个在用函数**（靠冒烟测试才发现并回滚）；
- 行数与可维护性没有因果关系，`app.js` 现在 1156 行仍然能工作，说明真正的问题是**职责混在一个文件里**，不是行数多。

替代规则：
1. **按职责分文件**，不按行数砍：一个文件只负责一类事（如 `md.js` 只做渲染、`app/api.js` 只做请求、`app/width.js` 只做宽度）。新增一类职责就新增一个文件。
2. **只对有实际消耗的东西设上限**：前端四文件合计 ≤ 320KB（传输）、进程 RSS ≤ 150MB（内存）、单请求体 ≤ 2MB、索引 ≤ 50MB、报告 ≤ 450 行。
3. **禁止以「压缩行数」为目的改写代码**：合并语句、去掉换行、把回调压成一行都属于这一类。要减行只能靠**删真正的冗余**或**拆文件**。
4. 若某文件超过 800 行：**先判断是否该拆模块**，在回报里说明判断结论；不得为了满足数字而删功能。
5. 批量删代码必须用「按函数/按 AST 定位」的方式，禁止用跨函数的正则批量替换；删完必须跑全量测试并在回报里列出删掉的符号名。
6. store* 拆分后单文件行数由职责决定，不设行数上限；本表只记录职责边界。
## 4.7 字数与粘贴转换（v7）

### 字数
`GET /api/entries` 的每个条目**新增 `chars`**：正文字符数（剔除 front-matter、去掉所有空白字符后计数）。
前端列表第二行显示 `chars`，不再用 `excerpt` 的长度（用户实测：列表写「2 字」，实际正文几百行）。

### 粘贴转换
```
POST /api/ingest/text
  Body: {"text": "<原始粘贴内容>", "html": "<剪贴板的 text/html，可选>"}
  → 200 {"markdown": "...", "detected": "html|markdown|text|mixed",
         "stats": {"chars": N, "lines": N, "headings": N, "lists": N},
         "warnings": ["..."]}
  → 400 {"error":"缺少内容"}
```
规则：
1. 有 `html` 且非空 → 走 HTML→Markdown 转换器（复用 wechat 那套，通用 HTML 也适用）；
2. 无 html：若文本已含 Markdown 特征（`# `、围栏、`- `、表格竖线 ≥2 处）→ `detected:markdown`，只做格式体检（不改内容）；
3. 否则按纯文本结构推断 `detected:text`：
   - `1. xxx` / `1、xxx` / `一、xxx` 连续 ≥2 行 → 有序列表；
   - `- ` / `• ` / `· ` 开头连续 ≥2 行 → 无序列表；
   - 整行 ≤ 30 字、无句末标点（。，；！？）、且下一行是内容 → 提升为 `## ` 标题；
   - 行首缩进（≥2 空格或 Tab）且前一行是列表 → 嵌套列表；
   - 其它连续行 → 段落（空行分段）；
4. **不改写任何文字内容**（只调整结构标记），`warnings` 里说明做了哪些推断；
5. 上限：输入 ≤ 200KB，超出 413。
## 4.9 批量链接导入（v8）
```
POST /api/batch  {urls:[...] | text:"一行一个链接", delay?:秒}
  → 200 {job_id, total, state}   400 无有效链接 / 超过 50 条
GET  /api/batch/<job_id> → {id,state,total,done,ok,failed,items:[{url,status,entry_id,error,kind,ms}]}
```
规则：按域名分流（mp.weixin.qq.com → wechat 管线，其它 → ingest.webpage）；单线程顺序 + 默认 2.5s 间隔；
每条完成即落盘 `_derived/jobs/<id>.json`；`source` 已存在则 `skipped`；单条失败不影响后续；上限 50 条。

## 4.10 本地 HTML 文件导入（v8）
```
POST /api/import/html {filename, html, save?:true}
  → 200 {ok, id, title, chars, images}   save=false 时返回 markdown 预览
  → 400 无内容 / 413 超 8MB / 422 解析失败
```
正文提取：优先 `<article>/<main>`，否则取文本量最大的容器，剔除 nav/footer/aside/script/style；
标题取 `<title>`，缺失或等于文件名时回退到正文首个标题行；图片保留原始地址（不做本地化）。
## 4.11 版本历史 / 回收站（v9 · P0）

### 写历史（保存钩子）
任何对已有条目的写操作（PUT /api/entry/<id>、revert）**在覆盖前**先把旧文件内容复制到
`_derived/history/<id>/<YYYYmmdd-HHMMSS>.md`（含原 front-matter，原样字节级拷贝）。
每个 id 只保留**最近 20 份**，更旧的删除。写历史失败只记日志，**不得阻断保存**。

```
GET  /api/entry/<id>/history
  → 200 {id, items:[{ts:"20261106-231500", size:1234, chars:900, title:"..."}]}   // 新→旧
GET  /api/entry/<id>/history/<ts>
  → 200 {ok, ts, meta:{...}, body:"..."}
POST /api/entry/<id>/revert  {"ts":"20261106-231500"}
  → 200 {ok, id, restored_from: ts}   // 恢复前同样先给当前版本存一份历史
```

### 回收站
```
GET  /api/trash
  → 200 {items:[{path:"_trash/2026-11-05/xxx.md", id, title, type, deleted_on, size}]}  // 新→旧
POST /api/trash/restore {"path":"_trash/2026-11-05/xxx.md"}
  → 200 {ok, id, path}   // 放回按 type 推导的目录；同名已存在则加 -1/-2 后缀
  → 400 path 不在 _trash/ 下；404 文件不存在
```

### 自动保存（纯前端，不入契约）
编辑时防抖把 `{body,title,at}` 写 `localStorage.kb.draft.<id>`；重新打开该条目且草稿晚于正文、内容不同时提示恢复。
### §4.7 规则 2 修订（v9）
`looks_like_markdown` 改为**计分制**（先剔除围栏内容，围栏里的 `#` 是 shell 注释）：
- 围栏外出现 `# 标题` → **+2（决定性）**
- 存在代码围栏 → **+2（决定性，重排会揉坏代码）**
- 表格行 ≥2 → +1；`- ` 项目符号 → +1
- 总分 **≥2** 才判定为 Markdown（原样放行 + 体检），否则走结构推断。
推论：只有 `- ` 列表、只有编号行、只有 `#`（但在围栏内）的纯文本，一律走推断；推断结果对这类输入应与原文一致。
## 4.12 导出 / 双向链接 / 模板（v10 · P1）

### 导出
```
GET /api/entry/<id>/export?format=md|html
  → 200 附件（Content-Disposition: attachment; filename="<id>.<ext>"）
    md   : 原文件（含 front-matter）
    html : 独立可打印页面，内联 CSS（正文 h1-h6/p/ul/ol/table/pre/code/blockquote/img 有样式），无外链
GET /api/export/archive
  → 200 application/zip，含 vault 下全部 .md 与 99-attachments/**
    排除 _derived/、_trash/、.history
```

### 双向链接
```
GET /api/entry/<id>/links
  → 200 {outgoing:[{id,title,exists}], backlinks:[{id,title,count,contexts:["..."]}]}
```
规则：正文 `[[目标]]` 为出链，目标可写 id 或标题（先按 id、再按标题匹配，模糊到唯一标题也算）；
目标必须是笔记名：至少含一个 ASCII 字母或 CJK 汉字，且不含半角 `,` / 全角 `，`；矩阵下标（`[[0.07, 0.10]]`）、纯数字、日期、分隔线不计为链接（U-04）；
backlinks 为**全库扫描**（上限 500 篇，超过则 degraded:true 并在结果里标注）；contexts 取命中行前后 ≤60 字，最多 2 条。

### 局部关系图与个人操作记录（2.0）
```
GET /api/entry/<id>/graph
  → 200 {center, nodes:[{id,title,type,center?}], edges:[{from,to,kind}], truncated, degraded}
GET /api/activity?limit=100&offset=0
  → 200 {items:[{at,action,id,title,type,detail?}],total,limit,offset,has_more}
PATCH /api/tags {name, active}
  → 200 {ok:true,name,active}
```
- 局部关系图只展示当前条目的一跳邻居：显式出链、反链、同组件、共享标签；最多 30 个邻居，同组件与共享标签各有数量上限。扫描或解析不完整时通过 `truncated` / `degraded` 标记。
- 操作记录写入 `_derived/activity.jsonl`，最多保留 1000 条；只包含时间、操作类型、条目标识和简短说明，不记录正文、请求体或 AI 对话。连续 60 秒内同一条目的自动保存合并为一条。
- 操作记录列表是个人使用记录，不提供多人身份归因；活动记录不能替代知识历史版本或备份。
- 标签停用状态保存在 `_derived/tag-state.json`。停用只从“标签生成组件”的新建候选中隐藏标签，不改写或移除现有笔记上的标签；`GET /api/tags` 返回使用篇数和 `active` 状态。

### 模板
```
GET /api/templates  → {items:[{name, title, body}]}   来源 vault/_templates/*.md
POST /api/templates/<name>/instantiate {title?, meta?} → {id, path}
  name 只允许 [a-z0-9-]+；模板不存在 404
```
首次启动若 `_templates/` 不存在，写入两份内置模板：`incident`（现象/影响/证据链/根因/处置/待办）与 `runbook`（适用场景/前置检查/步骤/验证/回滚）。
## 4.13 待办中心 / 知识库体检（v11）

```
GET /api/todos
  → 200 {total, open, items:[{id, title, text, line, done, date, type, tags}]}
```
- 扫描全库正文里的 `- [ ]` / `- [x]`（也接受 `* [ ]`），**跳过代码围栏内**；
- `text` = 去掉勾选框后的文字；`line` = 该行在正文中的 1-based 行号（前端据此写回）；
- 排序：未完成在前，其次按 date 新→旧。

知识库体检（四类体检 + 到期复核，`stats` 六键）的接口形状与判定规则见 §4.17。
## 4.14 收藏置顶 / 版本对比 / AI 草稿（v12）

### 收藏（pinned）
- front-matter 新增字段 `pinned: true`（缺省 false）；
- `GET /api/entries` 每条返回 `pinned`；`PUT /api/entry/<id>` 的 `meta.pinned` 可改；
- 排序**后端不变**（仍按 date/mtime），置顶由前端处理。

### 版本对比（diff）
```
GET /api/entry/<id>/diff?from=<ts|current>&to=<ts|current>
  → 200 {from, to, lines:[{op:"same|add|del", text}], stats:{add, del, same}}
```
- `ts` 为历史版本时间戳（同 §4.11）；`from`/`to` 省略时 = 上一版 → 当前；
- 用 `difflib.SequenceMatcher` 按行比较，输出顺序即文本顺序；
- `from`/`to` 非法 → 400；条目不存在 → 404。

### AI 转录 → incident 草稿
```
POST /api/ai/incident-draft
  Body: {"text": "<终端转录或口述>", "title": "可选"}
  → 200 {ok, title, markdown, sections:["现象","证据链",...], evidence:[{line, quote}], truncated}
  → 503 AI 未配置 / 400 无内容 / 413 超 12k 字符
```
约束：
- **只能依据转录内容**，不得编造；信息不足的段落写「（转录中未体现）」；
- `evidence` 必须给出转录里的**行号 + 原文片段**（≤80 字），至少 3 条；
- 输出 Markdown 骨架：`## 现象 / ## 影响 / ## 证据链 / ## 根因（推断）/ ## 处置 / ## 待办`；
- 走同一套脱敏（§4.6）与预算；产物**不写入 vault**，只返回给前端预览。
## 4.15 文件夹（虚拟目录，v13 · 2026-11-12）

- 需求：「直接在文件夹中新建笔记，那样就不用给笔记打标签了」。
- 数据：front-matter `folder`（`A/B`，空=未分类），文件不移动；规范化唯一入口 `server/store.py:292 normalize_folder()`；`type` 字段保留写盘但界面/过滤不再使用。
- API：`GET /api/folders` → `{folders:[{path,count}],unfiled,total}`（父级不累加子级）；`/api/entries?folder=&subtree=1`（无参=全部，`folder=`=未分类）；写入接受 `folder` 并回带；搜索 `folder` 过滤且该文件夹 0 命中不降级。
- 界面：树（全部笔记/未分类/各文件夹，`▾`折叠、`＋`原地新建、`＋ 新建文件夹`）、阅读态面包屑「移动」、编辑态标题行右侧位置胶囊、手机选完文件夹自动开全宽列表面板（关闭条 `← 名称 · 条数`）。
- 验收：393 单测；生产 390×844 与 1440×900 真点击通过；详见 `docs/folders.md`。

## 4.16 超大文档阅读性能（v14 · 2026-11-17）

- 场景：单篇 1.3MB / 110 万字（生产 `2026-11-17-entry-044c50`「LLM」，9099 个顶层块、5 万节点）。
- 契约：`static/app.js::paintBody()` 对渲染后 HTML ≥ `HUGE_HTML`（400KB）走**分片上屏**——先 `template.innerHTML`（惰性解析，不触发布局），再按帧 append，块数 64 倍增到 `PAINT_MAX`（1500）；全部追加完才调 `enhanceReader()`；`paintToken` 防止切笔记串台；用户滚动中（`lastUserScroll` 距现在 < `PAINT_QUIET_MS` 140ms）暂缓追加，最多缓 `PAINT_DEFER_MAX` 1500ms。
- **禁止回退到 `content-visibility: auto`**：实测打开 5149→3111ms 但滚动崩坏（40 步产生 66 次 longtask / 5118ms，且持续劣化），已否决，理由与数字写在 `static/style.css` S55 块注释里。
- TOC 点击：`bodyEl.children.length > 400` 时用 `scrollIntoView({block:"start"})` 瞬时定位（平滑滚动在长文档里落点漂几千 px）；滚动监听用 rAF 节流算大纲高亮。
- 生产实测（隧道 + 真登录）：首屏内容 5149→**2300ms**，全量追加完 5792ms，加载后滚动 5 次 longtask / 294ms（worst 74ms），TOC 落点 top=124。
- 400KB 以下的文档仍走单次 `innerHTML`（不引入额外帧开销）。

## 4.17 P1 字段读取 / 过滤 / 聚合 / 到期体检（v15 · P1）

front-matter 新字段（§3 解析规则不变）：`risk`、`readonly`、`env`、`expires`、`severity`、
`signature`、`command`、`component` 现在由列表投影读出——缺失时字符串键为 `""`、`readonly` 为
`false`、`signature` 为 `[]`；既有投影键一个不少、不改名。

```
GET /api/entry/<id>/aggregate
  → 200 {component, total, groups:{<type>:[{id,title,type,status,date}]}, degraded?}
  → 400 {error:"仅 system 条目支持聚合", detail:<id>, field:"type"}   条目 type ≠ system
  → 404 / 422 与 GET /api/entry/<id> 一致（条目不存在 / 条目解析失败）
```

规则：
- 只有 `type=system` 的条目可聚合；组件名取 `component`，缺失回落 `title`；
- 归组条件：条目的 `systems` **任一项**与组件名大小写不敏感全等；按 `type` 分组，组内按 `date` 倒序，元素 `{id,title,type,status,date}`；
- `groups` **只含命中的 type**（前端按「缺失=0」处理），不补空数组；
- 计数口径与 `GET /api/components`、`GET /api/entries?system=<组件名>` 完全一致：组件笔记自身命中同名 `systems` 时同样计入 `total` 与 `system` 组；
- 全库扫描上限 `COMPONENT_SCAN_LIMIT=500`，超上限置 `degraded:true`（字段名同 §4.12）。

```
GET /api/entries?system=&risk=&env=
GET /api/search?q=<词>&system=&risk=
```

规则：
- `system`：大小写不敏感，匹配 `systems` 任一项（strip 后比较）；
- `risk` / `env`：逗号分隔多值，**ANY** 语义，大小写归一后全等比较；`risk` ∈ {low, medium, high}，`env` ∈ {prod, staging, lab, any}；
- 未知值 400，风格与既有 type 校验一致：`{"error":"未知 risk","detail":"允许: low, medium, high","field":"risk"}`（env 同形，field=`env`）；`/api/entries` 不对 `system` 做白名单校验；
- 检索侧 `system` / `risk` 过滤作用于候选行（不改索引 schema、不加迁移）；带过滤时 `total` 与返回条数一致，无过滤时沿用既有 FTS 命中计数；
- `signature` 加权：查询词（含 bigram）出现在条目 `signature` 任一项时排序权重 `+SIGNATURE_BONUS=4.0`（`TITLE_BONUS=2.0` 的两倍，即「提升一档」）；只出现在 `signature` 的词也能被检索到（候选不足时按 id 补扫）；既有 bigram + idf 兜底策略不变。

```
GET /api/audit
  → 200 {untagged, deadlinks, duplicates, stale, expiring,
         stats:{total,untagged,deadlinks,duplicates,stale,expiring}, truncated?}
```

规则：
- `untagged`：`tags` 与 `systems` 都为空，元素 `{id,title,date,chars}`；
- `deadlinks`：正文 `[[目标]]` 解析后找不到对应条目（复用 §4.12 的 link_targets 与匹配规则），元素 `{from, from_title, target}`；
- `duplicates`：标题归一化（去空白/全半角/大小写）后相同的分组，只报 ≥2 的组，元素 `{title, ids:[...]}`；
- `stale`：文件 mtime 距今 ≥ 90 天，元素 `{id, title, date, days}`，`days` 为天数；
- 新增顶层 `expiring`：`expires` 已过期或 30 天内到期的条目，元素 `{id,title,expires,days}`，`days` 为剩余天数（已过期为负），按 `days` 升序，上限 `AUDIT_LIMIT=200`；
- `untagged` / `deadlinks` / `duplicates` / `stale` 的键名、结构、顺序不变；`stats` 为六键，**含 `expiring`**（= `len(payload["expiring"])`，审计 C2 修复：体检页「即将到期」与首页「今日复核」同源）；`truncated:true` 由任一类（含 `expiring`）超上限触发。
- 全部只读，各数组上限 `AUDIT_LIMIT=200`，超出时在该数组尾部不再追加。

## 4.18 回收站彻底删除 / 书签接口降噪（v16 · P1）

### 回收站列表字段（§4.11 扩展）
`GET /api/trash` 的每个 item 在既有键之外补齐（`deleted_on` 保留，兼容旧前端）：

```
GET  /api/trash
  → 200 {items:[{path, id, title, type, folder, deleted_at, deleted_on, size, mtime}]}   // 新→旧
```

- `deleted_at`：删除日期目录名（`_trash/<YYYY-MM-DD>/` 的日期段；目录名不合规时按 mtime 推断），等同 `deleted_on`；
- `folder`：front-matter 里的原文件夹，未分类/条目解析失败为 `""`；
- `size`：字节数；`mtime`：浮点秒；列表按 `(deleted_at, mtime)` 倒序。

### 彻底删除

```
POST /api/trash/purge  {"path":"_trash/2026-11-05/xxx.md"}   单条
POST /api/trash/purge  {"all": true}                        清空
  → 200 {ok, removed:<int>, failed:[{path,error}], path?}    // path 仅单条时回带
  → 400 {error:"path 不在 _trash/ 下", detail, field:"path"}  越界 / 绝对路径 / 非 .md
  → 400 {error:"缺少必填字段 path 或 all"} / {error:"path 与 all 只能二选一"}
  → 404 {error:"文件不存在"}                                   路径合法但文件已不在
  → 405 任何非 POST 方法（GET/HEAD 亦 405）；无会话 cookie → 401
```

规则：
- 目标路径经 `realpath` 解析后必须仍位于 `<vault>/_trash/` 之内（前缀校验）且以 `.md` 结尾；软链指向库外同样拒绝；
- 删除用 `os.remove`（软链只删链接本身）；删空的日期目录顺手 `rmdir`，失败静默；`_trash/` 本身与 vault 根不动；
- `{"all":true}` 只删 `_trash/**/*.md`，隐藏文件与非 `.md` 保留；逐条容错并计入 `failed`，`ok = not failed`，`removed` 为成功条数；
- `{"path":""}` 与 `{"all":true}` 同用视为「清空」；`path` 非空且 `all:true` 一律 400（二选一）；
- `/api/trash` 与 `/api/trash/restore` 行为不变。

### 书签接口（§4.4 修订 · U-27）

```
GET /api/wechat/bookmarklet-info
  → 200 {configured:false, reason:"未配置 ingest token", hint:"<一句可读说明>"}  // token 未配置
  → 200 {configured:true, base_url, token}                                   // 已配置：原字段不变
  → 401 {error:"需要认证", detail, hint}                                      // 既非反代、token 也不对
```

- **未配置 token 不再返回 503**：前端每次页面加载都会调它，503 会在控制台刷一条红条；改为 200 + `configured:false`，前端静默降级为「复制正文」书签；
- 未配置分支只回 `configured`/`reason`/`hint`，不含任何 token 材料；反代头 / `X-KB-Token` 两道闸门保持不变；
- 已配置时载荷只**新增** `configured:true`，`base_url`、`token` 字段名与取值不变。

## 4.19 Runbook 验证闭环（v19 · BE-1）

### front-matter 扁平字段（§3.1 扩展）
`KNOWN_ORDER` 末尾追加五个扁平字段，只对 Runbook 有意义，其他类型留空不写：

| 字段 | 形态 | 含义 |
| --- | --- | --- |
| `verify_at` | 字符串 `"%Y-%m-%d %H:%M"`（本地时间） | 最近一次验证通过的时刻 |
| `verify_body_hash` | 16 位 hex | 验证时正文原始字节的 `sha256` 前 16 位 |
| `verify_env` | 字符串 | 验证时的适用环境 |
| `verify_version` | 字符串（≤120 字） | 验证时的适用版本 |
| `verify_evidence` | 列表，每项一行字符串 | 验证证据，形如 `"2026-12-10 21:00 手动执行 systemctl restart etcd 成功"` |

`verify_evidence` **不进** `LIST_FIELDS`（避免 create/PUT 给每条目注入空的 `verify_evidence: []` 噪声），读取一律用 `as_list`。

### 验证入口

```
POST /api/entry/<id>/verify  {"revision":"<GET 返回的版本>","env":"prod","version":"1.4","evidence":["…"]}
  → 200 {"entry": <summarize 结果>, "runbook": <GET 条目结果>}
  → 400 验证环境、版本或证据格式无效
  → 400 {"error":"仅 Runbook 支持验证","detail":""}       // 条目 type != runbook
  → 404 {"error":"条目不存在","detail":"<id>"}
  → 409 笔记版本已变更，须重新阅读后提交
  → 428 缺少 revision
  → 405 任何非 POST 方法（GET/HEAD 亦 405）；无会话 cookie → 401
```

规则：
- 两个复核入口接受最多 120 字的单行环境和版本。环境必填，版本可缺省。快捷复核的证据可缺省，提供时最多 20 条单行文本，每条最多 200 字。
- 快捷复核和登记复核共同追加 `review_log`。快捷记录标为 `source: "quick_verify"`，沿用手册已有的复核到期日。复核结果中的 `review.pending` 与 `review.reason` 说明该记录是否覆盖手册当前适用范围。
- 写盘前用 `snapshot_history` 存一份历史（同一次写入只产生一份历史，验证本身不再额外快照）；
- 写入的是「正文原始字节」的 hash：正文只改一个空格也会失配。

### 待复核（派生值，不写盘）

```
pending = type=="runbook" and status=="verified"
          and (verify_body_hash != sha256(body)[:16]
               or (env 非空 and verify_env != env)
               or (version 非空 and verify_version != version))
```

- `env` / `version` **只在条目自己声明了该字段时**参与比较（`""` 表示「环境/版本通吃」，否则刚验证完就会误报）；
- `summarize()` 增 `verify_at` / `verify_body_hash` / `verify_env` / `verify_version` / `verify_evidence` / `review_pending`(bool) / `review_reason`（`"正文已修改"` | `"适用环境变化"` | `"适用版本变化"` | `""`，按此优先级取第一条命中）；
- 只改标题/标签/其他 meta 时 `verify_*` 不变，`review_pending` 保持 `false`；
- 历史数据：v19 之前手工标成 `verified`、从没走过验证入口的 Runbook 没有 `verify_body_hash`，按派生判据会一律进入待复核（`reason="正文已修改"`），重新验证一次即转正常。

### PUT 闸门（§3.1 修订）

```
PUT /api/entry/<id>  {"meta":{"status":"verified"}}
  → 400 {"error":"请通过验证入口标记","detail":"POST /api/entry/<id>/verify","field":"status"}
```

- 触发条件：条目 `type=="runbook"`、合并后 `status=="verified"`、请求的 `meta` **显式携带** `status`、且 `verify_body_hash` 与当前正文 hash 不符；不落盘、mtime 与 md5 均不变；
- 请求不携带 `status` 时不受闸门影响：已验证的 Runbook 仍可正常保存正文/标题/标签（这正是进入「正文已修改」待复核态的唯一途径）；`status` 置为 `draft`/`deprecated`/`""` 同样不受影响。

### 体检接口（§4.17 扩展）

```
GET /api/audit
  → 200 {untagged, deadlinks, duplicates, stale, expiring, pending_review,
         stats:{total,untagged,deadlinks,duplicates,stale,expiring,pending_review}, truncated?}
```

- `pending_review`：`{id,title,folder,verify_at,reason}`，`reason` 取自上面的 `review_reason`（非空才入列），每页最多 `AUDIT_LIMIT=200` 条。查询参数 `pending_page` 选择待复核页，并返回 `pending_review_pagination: {page,pages}`。统计 `stats.pending_review` 计入所有待复核手册；
- `truncated` 标识至少一类的总数超过单页上限。

## 4.20 故障—问题—变更关联链（v19 · BE-1）

### 字段
- `relations`：front-matter 列表字段，进 `LIST_FIELDS`（与 `related` 同样在 create/PUT 时归一为列表，缺省 `[]`）；元素是 `"type:id"` 字符串，`type` ∈ `incident|problem|change|runbook|guide|system`；
- 写入侧无需新接口：走现有 `PUT /api/entry/<id>`（`{"meta":{"relations":["problem:…","runbook:…"]}}`）；`as_list` 已能接住列表与逗号分隔字符串。

### 链路查询

```
GET /api/entry/<id>/chain
  → 200 {"id", "chain":[{"type","id","title","status","exists","verified"}],
         "broken":["problem:xxx"], "scanned": n, "degraded": true?}
  → 404 条目不存在；405 非 GET/HEAD；无会话 cookie → 401
```

规则：
- 链路 = 该条目的**出边**（自身 `relations`，保持书写顺序，**出边在前**）+ **入边**（全库扫描 `relations` 反查指向本条目者，按扫描顺序追加）；
- 目标解析失败或条目不存在：节点仍占位（`exists:false`，`title`/`status` 为 `""`，`verified:false`），并把原始 `"type:id"` 串按顺序放进 `broken`；`type` 不在允许集合、缺 `id`、写成 `"problem"` 这类坏串同样进 `broken`；
- `verified`：目标条目 `type=="runbook" and status=="verified"` 才为 `true`（不代表复核未过期，待复核请用 §4.19 的 `review_pending`）；
- 全库扫描上限 `RELATION_SCAN_LIMIT=500`，超限置 `degraded:true`（入边可能不全，出边不受影响），`scanned` 为实际扫描条目数。

### 组件页聚合（§4.16 扩展）

```
GET /api/entry/<id>/aggregate
  → 200 {component, total, groups, chain:{incident, problem, change, runbook}}
```

- `chain` 的四项与上面同一条目的 `/chain` 结果按类型计数完全一致（出边 + 入边，仅统计这四种类型；`guide`/`system` 等其他类型只出现在 `/chain` 里，不计数）；
- 原有 `component` / `total` / `groups` 键名与语义不变。

## 4.21 编辑与列表完善（v19 · BE-3）

### 保存冲突（草稿保护）
- `PUT /api/entry/<id>` 接受顶层 `base_mtime`（整数秒，取自列表项 `mtime`）；
- 提供且 `int(os.path.getmtime(path)) != base_mtime` → 409：
  `{"error":"条目已被外部修改","detail":"服务器上的版本比你打开时新","server_mtime":<int>,"field":"base_mtime"}`，不写盘；
- 浏览器保存时传入打开编辑或创建草稿时的 `revision`，正文更新缺少该字段返回 428。若提供的 `revision` 与当前版本不符，返回 409，并在 `server_revision` 中返回当前版本。用户确认覆盖后以该版本提交；
- `GET /api/entry/<id>` 顶层返回 `mtime`（整数秒，`int(os.path.getmtime(path))`），供前端在打开编辑时记录基线；404/422 分支不返回该键。

### 标题修改只重写 front-matter
- 请求体不含 `body`，且 meta 补丁不含 `type`/`date`（`folder` 允许，虚拟目录不换路径）时走 `store.write_meta_only(path, meta)`：
  二进制读出原文件，切出 `---\n … ---\n` 头与正文原始字节，头用 `serialize_header` 重渲染，正文原样写回；
- 正文含 `\r\n` 时，改标题后正文字节、md5 与 `\r\n` 计数均不变；
- 请求体含 `body` 时保持整篇重写。

### 列表分页 + 按需读正文
```
GET /api/entries?page=1&page_size=50&type=&tag=&q=&folder=
  → 200 {"entries":[…],"total":n,"page":n,"page_size":n,"has_more":bool,"body_reads":n}
```
- 带 `page` 或 `page_size` 才进入分页；`page` 1 起（默认 1），`page_size` 默认 50、上限 200；
- 先 `store.read_meta(path)`（只读到第二个 `---` 行，最多 64KB）做筛选与计数，再只给当页条目 `read_entry` 生成 excerpt/chars/review 字段；
- `body_reads` = 本次真正读取正文的篇数；`q` 需要 excerpt，带 `q` 时退回逐篇读正文，`body_reads` 如实上报全量读取篇数；
- `total` 是筛选后的真实总数（无扫描上限，不截断），因此不需要 `degraded`；
- 不带 `page`/`page_size` 时保持旧行为：`{"entries":[…]}`，受 `limit` 限制。

### 阅读页复核状态
```
GET /api/entry/<id>
  → 200 {"id","meta","body","review":{"pending":bool,"reason":str,
         "verified_at":str,"verify_env":str,"verify_version":str}}
```
- `pending`/`reason` 直接复用 `store_listing.verify_reason(meta, body)`；`verified_at` 取自 `meta.verify_at`；
- 列表投影与 `summarize()` 的现有键不变。

## 4.22 方法别名的请求体（v19 · BE-4）

### POST /api/entries（§4 路由表补充）

```
POST /api/entries  {"type":"runbook","title":"…","body":"…","folder":"ops"}
  → 201 {"id":"<id>","folder":"<folder>"}
```
- 与 `POST /api/entry` 走同一个 `api.create_entry`：必填字段（`type` / `title`）、400 校验、`folder` 语义、落盘路径、索引刷新完全一致，响应只有 `id` 与 `folder` 两个键；
- 鉴权与 `/api/entry` 一致：无会话 cookie → 401 `{"error":"未登录"}`；
- `GET` / `HEAD` `/api/entries` 行为不变（§4.21 分页与 `{entries}` 单键返回都保留）。

### 拒绝响应先读掉请求体（keep-alive 连接不被残留 body 污染）

- 缺陷（实测）：`POST /api/entries` 返回 405 时没有读取请求体，JSON 残留在 keep-alive 连接里，下一条请求被解析成 `{json}POST` → `HTTP 501 Unsupported method ('{json}POST')`；
- 修复：在 HTTP 层，凡「读完请求体之前就拒绝」的响应（401 未登录 / 404 接口不存在 / 405 方法不允许）发出前，若请求带 `Content-Length`（或 `Transfer-Encoding: chunked`）且尚未读过 body，先把 body 读完丢弃；
- 上限与 `_read_body` 同源（`MAX_BODY_BYTES` = 16MB）；声明长度（或 chunked 累计）超上限时**不再读取**，先 `close_connection = True` 再发响应——残留字节宁可断连也不读掉一半；`413 请求体过大` 同样先断连再响应；
- 因此 `POST /api/nope`（带 body，404）与 `POST /api/search`（带 body，405）之后，同一连接上的下一条请求仍正常解析；
- 「是否已读 body」是**请求级**标记：keep-alive 连接复用同一个 handler 实例，`Handler.parse_request` 在每个请求解析前把它复位。否则上一个请求（例如登录）读过的 body 会让拒绝响应误判「已读」而跳过丢弃，实测下一条请求被解析成 `{"q": "x"}GET /api/health HTTP/1.1` → `400 Bad request syntax`；
- `Handler.timeout = 30`：声明了 `Content-Length` 却不发 body 的半截请求不会无限期占住 worker 线程。
- 既有状态码与响应体不变：200/201/400/401/404/409 的判定与载荷一字未改，改变的只是连接可复用性。

## 4.23 AI 会话与引用可信度（v19 · BE-2）

### POST /api/ai/ask（会话化）

```
POST /api/ai/ask  {"q":"…","mode":"qa|diagnose|command|runbook","session_id":"<16hex>","top_k":N}
  → 200 {"answer":"…","cites":[{"id","title","version","mtime","alive","seq"}],
         "refused":false,"reason":"","missing":[],"invalid_cites":0,
         "session_id":"<16hex>","turn":N,"history_turns":K,"sent_chars":N,"redacted":N}
```

- `session_id` 可省略：省略时服务端新建会话并在响应里回填；传入非法值（非 16 位小写 hex）按新建处理，不会 500，也挡路径穿越。
- `turn` 是会话**累计**轮次（本地裁剪不会让它回退）；`history_turns` 是本轮实际带入的上文轮数。
- 工作台为每个本机会话独立保存服务端 `session_id`。旧版会话保留本机记录，下一次发送首次建立独立的服务端会话。
- 省略 `history` 时使用服务端存档，附加上文块最多 3 轮，总长 ≤2000 字。显式传入 `history` 时只使用数组中最后 4 轮，`[]` 表示本轮无上文。会话文件保留最近 6 轮。
- 会话落 `<KB_STATE_DIR>/ai-sessions/<sid>.json`（缺省 `/var/lib/kb`），**不写进 vault**；写入走同目录临时文件 + `os.replace`。
- 引用 `cites[].version` 为源笔记原始 Markdown 的 SHA-256 前 16 位。只要回答使用的任一引用在生成期间失效或无法匹配到本轮证据，返回 `refused:true`、空答案和空引用，同时返回 `invalid_cites` 及原因。
- `missing` 是「还缺哪些信息」的规则化提示（最多 3 条），证据不足时非空；`mode=diagnose` 的回答需给出「修正判断」与「依据（本轮证据 id + 原话）」两段。
- `refused=true` 的分支与既有 `sent_chars` / `redacted` / `/etc/kb/ai.disabled` → 503 的开关语义不变。

### 前端会话（v19 · FE-3）

- 面板保存最近一次 `session_id`（localStorage），刷新后续用；「新会话」清空 `session_id` 与对话区。
- 回答上方显示「第 N 轮 · 参考 K 轮上文」，引用显示标题 + `version` 前 8 位并可跳转 `#/entry/<id>`；`invalid_cites>0` 与 `missing` 各渲染一行提示。

## 4.20 运行手册复核、标签治理与多轮问答

- `POST /api/entry/<id>/review` 接收 `revision`、`reviewer`、`outcome`、`evidence` 和 `next_review`。通过复核时需 `environment`，`version` 可缺省。结论为 `verified`、`changes` 或 `deprecated`。前两种必须指定未来复核日期，停用会清除日期。复核记录随 Markdown 元数据和历史快照保存，查询 Runbook 时通过 `reviews` 返回。过期版本返回 409。
- `GET /api/tags` 返回原标签和笔记数。 `PUT /api/tags` 接收 `{from,to}`，重命名或合并精确匹配的标签，返回 `{updated,failed}`。每篇成功修改的笔记各留一份版本快照。
- `POST /api/ai/ask` 新增可选 `history:[{q,answer}]` 和 `observation`。只取最近 4 轮，现场文本上限 12000 字。前序问题用于补充检索，模型可修正先前判断。全部上下文与引文一起脱敏，引用仅接受本轮实际发送的知识库片段。能读取原文时，`passages` 返回该片段对应的笔记版本。


### 核验历史 AI 引用

`POST /api/ai/citation-versions` 接收 `{"ids":["<笔记 ID>"]}`，每批最多 100 个 ID。需要有效登录会话。返回 `items: [{id,state,version}]`，其中 `state` 为 `present`、`missing` 或 `unavailable`。存在时的 `version` 为原始 Markdown 的 SHA-256 前 16 位，与问答引用中的版本字段同口径。核验读取知识库本地文件，无模型外发，历史引用保留当时的版本。
