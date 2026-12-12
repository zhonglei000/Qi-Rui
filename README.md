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
mkdir -m 700 -p /tmp/kbsecrets
read -rsp '设置本地开发密码: ' KB_DEV_PASSWORD; echo
printf '%s\n' "$KB_DEV_PASSWORD" > /tmp/kbsecrets/app.password
unset KB_DEV_PASSWORD
openssl rand -hex 32 > /tmp/kbsecrets/session.secret
chmod 600 /tmp/kbsecrets/app.password /tmp/kbsecrets/session.secret
export KB_SECRET_DIR=/tmp/kbsecrets
export KB_VAULT=/tmp/kbvault
export KB_INDEX_PATH=/tmp/kbvault/index.db
export KB_STATE_DIR=/tmp/kbstate
export KB_INGEST_TOKEN=devtoken
cd kb-app
python3 -m server.main --port 8481 --workers 2
```

打开 `http://127.0.0.1:8481/`，使用刚才设置的本地开发密码登录。服务启动前会检查密码文件和至少 32 字节的随机会话密钥；不会再使用固定默认密钥。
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

首次部署前，在目标服务器设置个人登录密码和随机密钥；不存在默认密码：

```bash
sudo install -d -o root -g root -m 0700 /etc/kb
sudo bash -c 'umask 077; read -rsp "设置 Qi-Rui 登录密码: " p; echo; printf "%s\n" "$p" > /etc/kb/app.password; unset p'
sudo sh -c 'umask 077; openssl rand -hex 32 > /etc/kb/session.secret'
sudo sh -c 'umask 077; openssl rand -base64 48 > /etc/kb/backup.key'
sudo chmod 0600 /etc/kb/app.password /etc/kb/session.secret /etc/kb/backup.key
sudo install -d -o root -g root -m 0700 /srv/kb-vault /var/lib/kb /var/backups/kb
```

从仓库根目录运行，脚本会进入 `kb-app` 构建版本包，切换版本目录并执行认证健康检查；升级健康检查失败会自动回退：

```bash
bash kb-app/deploy/install.sh <SSH主机别名或地址>
```

SSH 用户需要可免交互 sudo 或使用 root SSH。HTTPS 入口仍按 `kb-app/deploy/kb-nginx.conf` 配置证书路径并运行 `nginx -t` 后 reload。备份、恢复和升级说明见 [`kb-app/README.md`](kb-app/README.md)，人工场景验收见 [`kb-app/docs/1.0-acceptance.md`](kb-app/docs/1.0-acceptance.md)。

启动密钥放 `/etc/kb/`（`app.password`、`session.secret`、可选 `ai.token`、`ingest.token`、`backup.key`），运行态状态放 `/var/lib/kb/`。每日加密备份使用 `kb-backup.timer`；备份时会停止活动中的知识库服务，完成 Vault 与 SQLite 快照后自动启动，以保持同一时间点的一致性。停机时长取决于 Vault 体量和磁盘速度。保留的加密备份与备份密钥应分开安全保存。

## 约定

接口契约见 `kb-app/CONTRACT.md`；改动请保持「写唯一出口、读宽松归一」的存储约定。
