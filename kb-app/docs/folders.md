# 文件夹（虚拟目录）

> 2026-11-12 上线。需求原话：「增加类似于文件夹的功能，直接在文件夹中新建笔记，那样就不用给笔记打标签了」。

## 设计取舍（用户确认过）

| 决策 | 选择 | 理由 |
| --- | --- | --- |
| 物理 vs 虚拟 | **虚拟**：front-matter 加 `folder`，磁盘文件不移动 | 「文件即数据库」，移动文件会让路径、附件相对引用、历史目录全部失效 |
| 层级 | 任意多层（`Linux/Nginx/502`） | 单层不够用 |
| 「类型」 | 界面与过滤不再使用，`type` 字段仍写盘 | `type` 决定落盘目录（`10-incidents/`、`50-guides/` …），删字段要迁移 8 篇 + 改 ingest，收益为零 |
| 存量 | 8 篇全部 `未分类`，由用户自己拖 | 不做全量迁移，避免猜错分类 |

## 数据模型

- 字段：front-matter `folder: "Linux/Nginx"`；空串/缺省 = 未分类。
- 唯一规范化入口 `server/store.py:292 normalize_folder()`：strip、折叠 `//`、丢空段、单段 ≤40（`FOLDER_SEGMENT_MAX`）、总长 ≤200（`FOLDER_MAX`）、拒绝 `.`/`..`/前导点/控制字符；非法抛 `InvalidFolder`（`server/store.py:55`）。读侧 `read_folder()`（`:327`）宽松，坏数据按未分类处理不炸列表。
- 搜索索引 `search/index.py:26` 加 `folder TEXT`，`:65 _ensure_folder_column()` 发现缺列则 `ALTER TABLE` 后清空 `docs`/`docs_fts`，由 `ensure_index` 重建。

## API

| 端点 | 行为 |
| --- | --- |
| `GET /api/folders` | `{folders:[{path,count}], unfiled, total}`；父级计数不累加子级；字典序；上限 `FOLDER_LIMIT=500` |
| `GET /api/entries?folder=&subtree=1` | 无 `folder` = 不过滤；`folder=` = 仅未分类；`subtree=1` = 含子文件夹。非法名 → 400「文件夹名非法」`field=folder` |
| `POST /api/entry` / `PUT /api/entry/<id>` | 接受 `folder`，响应回带；`POST` **仍必填 `type`**，前端固定传 `"scratch"` |
| 搜索 | `folder` 列 + 过滤；该文件夹 0 命中时**不降级**到全局（`search/query.py:334 empty_due_to_folder`），保证「过滤结果是全集子集」 |

实现位置：`server/api.py:211 _folder_arg()`、`:228 folders()`、`:251 entries()`、`:293 _set_folder()`；`server/store_listing.py:38 folder_matches()`、`:71 list_entries()`；`search/query.py:96 _folder_sql()`（用 `substr` 前缀匹配而非 `LIKE`，因为 folder 允许 `_` 与空格）。路由挂在 `server/main.py:401`（5 行，与 `api.entries` 同款，非 GET/HEAD → 405）。

## 界面

- 左侧树：`全部笔记`（恒在最上）→ `未分类` → 各文件夹；`▾/▸` 折叠，行尾 `＋` 在该文件夹内新建，空处或树尾 `＋ 新建文件夹`。depth 缩进 `min(depth,5)*11`。
- 阅读态标题下 `未分类 ›` 面包屑 + 「移动」，可改归属；**编辑态**在标题行右侧有同名胶囊（`#ed-folder`），点击同样打开移动对话框。
- 手机（≤768）：选完文件夹自动关闭抽屉并打开列表面板（全宽），顶部关闭条显示 `← <名称> · <条数>`；点条目进阅读后自动收起。
- 首屏与列表都有 8 秒超时（`FIRST_LOAD_TIMEOUT_MS`），超时显示可点的重试，不会空白干等。

## 已知边界（未做，按需再议）

1. 平板 769–900px：树在抽屉里，但列表面板只在 ≤768 生效，该区间点文件夹只关抽屉回首页。
2. 浏览器返回键不能关面板：应用用 `replaceState` 不新增历史，返回会直接回 `/login`。关闭入口是返回条、底部「首页」、`Esc`。
3. 无左滑关闭手势。
4. `GET /api/folders` 复用 500 条扫描，超 500 篇时计数会少算（当前 8 篇）。

## 验收记录（2026-11-12，生产 https://www.master.hk.cn）

- 桌面 1440×900：`#list` x=52 w=267，`#list-close` 不显示，树顺序 `全部笔记 8 / 未分类 8 / ＋ 新建文件夹`。
- 手机 390×844：面板 x=0 w=390 h=748，右侧无底层内容透出（`elementFromPoint(389,400)` 命中 `.item`），关闭条 `← 全部笔记 · 8` / `← 未分类 · 8`，`scrollWidth=390`。
- 编辑态位置胶囊未被顶栏压住（y=164 > 顶栏 135）。
- 阅读态按 `e` 进编辑：标题不变、无未保存草稿。
- 单元测试 393 条通过（含 `tests/test_folders.py` 32 条）。