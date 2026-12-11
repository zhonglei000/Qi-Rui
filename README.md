# 知识库（kb）

自建的单用户笔记知识库：Markdown 落盘、全文检索、AI 问答、文件导入（PDF / DOCX / HTML / TXT / Markdown）、
文件夹与标签、回收站与版本历史，公网 HTTPS 单入口（密码 + TOTP 登录，限速与封禁）。

## 特点

- **文件即真相**：每篇笔记就是 vault 里一个 .md 文件，front-matter 存元数据（folder / tags / updated）。删除进 `_trash/`，改写前快照进 `_derived/history/`。
- **检索**：SQLite 索引 + IDF 加权、短语命中、相对质量比闸门；跨词 bigram 不再靠猜。
- **AI 问答**：先在本地检索证据，再把「命中原文片段」连同问题发给外部模型；发送前做脱敏（私钥 / AKIA / JWT / Bearer / URL query / 邮箱 / 身份证 / 银行卡 / 高熵串），UI 显示本次外发字数与脱敏处数，可一键停用外发。
- **PDF 导入**：不用 OCR。走 `pdftohtml -xml` 拿坐标 + 字号 + 字体族重建 Markdown（标题层级、代码围栏、表格、跨页代码块合并），并逐页渲染 PNG 附录保留原版排版。
- **部署**：单机 systemd + nginx；应用只监听 127.0.0.1，密钥放 `/etc/kb/`（只读），运行态放 `/var/lib/kb/`。

## 目录结构

```
kb-app/
  server/      HTTP 服务：路由、静态资源、鉴权与会话、存储层、文件夹登记表
  static/      前端（原生 JS，无构建步骤）：编辑器、列表、大纲、AI 面板、抽屉
  ingest/      导入管线：PDF 版面重建（pdflayout/pdfpages）、DOCX/HTML/TXT 转换、批量入库、整理
  ai/          AI 问答与摘要、外发脱敏、模型客户端
  search/      索引构建与查询
  wechat/      网页摘录与图片落盘（内容寻址）
  parse/       转写稿解析与审校
  tests/       单元测试（unittest）
  docs/        设计与审计文档
  deploy/      systemd unit、nginx 站点配置、安装脚本、抓取代理
  bin/         运维脚本
  mockups/     界面原型
kb-ai-design/  设计稿与方向稿
kb-research/   选型与调研笔记
```

## 本地运行

```bash
export KB_VAULT=/tmp/kbvault
export KB_INDEX_PATH=/tmp/kbvault/index.db
export KB_STATE_DIR=/tmp/kbstate
export KB_INGEST_TOKEN=devtoken
python3 -m server.main --port 8481 --workers 2
```

打开 `http://127.0.0.1:8481/`。首次运行没有密码文件时走单密码登录（见 `server/security.py`）。
依赖：Python 3.9+ 标准库；PDF 导入需要 poppler（`pdftotext` / `pdftohtml` / `pdftoppm` / `pdfimages`）。

## 测试

```bash
cd kb-app && python3 -m unittest discover -s tests
```

## Markdown 编辑器

CodeMirror 6 以静态资源随应用发布，运行 Python 服务时无需 Node.js 或 CDN。
修改编辑器扩展后，在 `kb-app/editor` 执行 `npm ci` 和 `npm run build`，
一并提交生成的 `kb-app/static/vendor/markdown-editor.js` 和许可证清单。
正文始终以 Markdown 原文保存，预览复用知识库的阅读渲染器。

## 部署

见 `kb-app/deploy/`：`kb.service`（systemd，含 ProtectSystem / MemoryMax 等加固项）、`kb-nginx.conf`（TLS、登录限速、CSP 等安全头）、`install.sh`。
启动密钥放 `/etc/kb/`（app.password、session.secret、ai.token、ingest.token、backup.key），运行态状态放 `/var/lib/kb/`。

## 约定

接口契约见 `kb-app/CONTRACT.md`；改动请保持「写唯一出口、读宽松归一」的存储约定。
