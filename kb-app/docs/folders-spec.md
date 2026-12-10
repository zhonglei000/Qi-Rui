# 文件夹（folder）功能：实现契约 v1

日期：2026-11-11。用户决定：虚拟文件夹（front-matter 字段，文件不移动）／任意多层／**废掉「类型」这个心智**／存量 8 篇全部「未分类」。

## 0. 原则
- 「文件即数据库」：folder 只写进 front-matter，**不移动任何 .md 文件**，不改目录布局（10-incidents / 50-guides 等照旧）。
- `type` 字段继续留在磁盘上（决定落盘目录），但**不再出现在界面，也不再作为过滤维度**；API 保留旧参数但 UI 不再发。
- 兼容：旧笔记没有 folder 字段 → 视为「未分类」，不写盘、不改文件。

## 1. 数据模型
- front-matter 新增可选键 `folder`，值形如 `Linux/Nginx/502`。
- 规范化函数（store 层）：strip → 连续 `/` 折叠成一个 → 去掉首尾 `/` → 去空白段；每段 ≤ 40 字符、总长 ≤ 200；段内允许中文/字母/数字/`-`/`_`/空格；拒绝 `.`、`..`、以 `.` 开头、含控制字符。非法 → 400 `文件夹名非法`。
- 空串或缺省 = 未分类。写入时若规范化为空，则**不写 folder 键**（保持文件干净）。
- `KNOWN_ORDER` 在 `tags` 之后插入 `folder`，仅影响键顺序，不影响解析。

## 2. 后端 API
### GET /api/folders
返回 `200 {"folders":[{"path":"Linux/Nginx","count":2}],"unfiled":6,"total":8}`。
- 统计来源：遍历全部条目（复用 listing 的扫描，上限同 /api/entries 的 500），按 folder 聚合；父级不自动累加子级计数（前端要合计就自己算）。
- 排序：按 path 字典序。

### GET /api/entries 增加两个参数
- `folder=<path>`：只返回 folder 完全等于该值的条目。
- `folder=<path>&subtree=1`：返回该路径及其子孙（前缀匹配 `path + "/"`）。
- `folder=`（显式空串）+ `subtree=1`：等同未分类（folder 为空或缺失）。
- 与现有 `type` / `tag` / `q` 参数可叠加，互不冲突。

### 写入路径
- `POST /api/entry` 接受 `folder`（可选）。
- `PUT /api/entry/<id>`（现有更新接口）接受 `folder`，值为空串表示移出到未分类。
- 两者都必须在响应 meta 里回带 `folder`（未分类时为 `""`），便于前端就地更新。
- 与 tag 一致：folder 变更走同一条写路径（原子写 + 历史版本 + 索引更新），不得绕过 store。

### 搜索
- `GET /api/search` 增加 `folder` / `subtree` 参数，语义同上；索引表 `docs` 增加 `folder TEXT` 列（启动时自动 ALTER + 重建索引，旧库无此列要能平滑升级）。
- 未分类的过滤：folder 为空串时匹配 `folder = '' OR folder IS NULL`。

## 3. 前端
- 侧栏 `#filters` 那排类型 chip **整体移除**（全部/随手记/事故/问题/手册），换成文件夹树 `#folders`：
  - 首行「未分类」+ 计数；下面按层级缩进的树，节点显示名称与计数，可折叠。
  - 点击节点 = 过滤列表（带 subtree，父节点看全部子孙）。
  - 节点悬浮出现「＋」：在该文件夹下新建笔记（POST /api/entry 带 folder），并直接进入编辑。
  - 顶部保留搜索框与「新建」按钮（新建默认未分类）。
- 笔记头部显示当前文件夹面包屑（未分类时显示「未分类」），点击可「移动到…」：一个轻量对话框，列出已有文件夹（datalist 可搜索）+ 允许手输新路径，确认后 PUT 更新 folder 并把当前列表/树刷新。
- 空态：树里没有任何文件夹时显示「还没有文件夹，笔记默认在未分类」一行提示。
- 样式沿用现有设计变量（--line / --text-3 / --r3 等），不要引入新配色体系；窄屏（≤640px）下侧栏抽屉里树可横向压缩、不换行溢出。

## 4. 迁移与兼容
- 存量 8 篇：folder 缺失 → 全部显示在「未分类」，**不批量改文件**。
- 导入（微信/HTML/文本）新建的笔记：folder 为空。
- 导出、历史、回收站、附件、待办、审计：不改语义；回收站还原后 folder 随 front-matter 一起回来。

## 5. 验收标准
1. `GET /api/folders` 在只有未分类笔记时返回 `unfiled=8, folders=[]`。
2. 新建到 `Linux/Nginx` 的笔记：文件仍在原类型目录、front-matter 有 `folder: Linux/Nginx`、`GET /api/entries?folder=Linux` 不返回它、`?folder=Linux&subtree=1` 返回它。
3. 把它移动到 `Linux`：front-matter 变成 `folder: Linux`，`/api/folders` 计数同步，旧路径下不再出现。
4. 非法 folder（`../etc`、`a//b` 规范化后合法、超长段、含控制字符）分别给出 400 或正确规范化。
5. 搜索带 folder 过滤与不带过滤结果自洽。
6. 现有 361 个测试全绿，新增覆盖：规范化、folders 聚合、entries 子树过滤、搜索过滤、PUT 改 folder 的原子写与索引更新。
7. 前端：类型 chip 不再出现；树点击能过滤；＋ 能在指定文件夹建笔记；面包屑能移动；窄屏不溢出；无 console 报错。