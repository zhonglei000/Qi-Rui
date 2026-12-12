# Qi-Rui 个人运维知识库

Qi-Rui 是面向单人使用的运维知识库。知识正文以 Markdown 文件保存在 Vault 中，SQLite 只负责全文检索索引；AI 接口为可选功能。服务不需要团队账号、协作审批或外部数据库。

## 运行要求

- Rocky Linux 9 / RHEL 9 系，Python 3.9 及以上，SQLite 含 FTS5。
- Nginx 负责 HTTPS 入口；Python 服务只监听 `127.0.0.1:8481`。
- 部署机需能通过 SSH 接收发布包，且 `sudo` 可执行 root 部署。
- 备份加密需要 OpenSSL。

## 首次安装

1. 在服务器生成应用密码、会话签名密钥和备份密钥。应用密码由个人自行设置，不存在默认密码：

   ```bash
   sudo install -d -o root -g root -m 0700 /etc/kb
   sudo bash -c 'umask 077; read -rsp "设置 Qi-Rui 登录密码: " p; echo; printf "%s\n" "$p" > /etc/kb/app.password; unset p'
   sudo sh -c 'umask 077; openssl rand -hex 32 > /etc/kb/session.secret'
   sudo sh -c 'umask 077; openssl rand -base64 48 > /etc/kb/backup.key'
   sudo chmod 0600 /etc/kb/app.password /etc/kb/session.secret /etc/kb/backup.key
   sudo install -d -o root -g root -m 0700 /srv/kb-vault /var/lib/kb /var/backups/kb
   ```

2. 将源码检出到部署机以外的开发机，在项目根目录执行：

   ```bash
   bash deploy/install.sh <SSH主机别名或地址>
   ```

   SSH 用户需要有免交互 `sudo` 权限，或直接使用 root SSH。脚本会构建版本归档、部署到独立版本目录、切换 `/opt/kb/app`，然后用本机认证健康检查验证版本。首次部署失败时会停止服务并报告失败原因。

3. 配置 HTTPS 入口。将 `deploy/kb-nginx.conf` 复制到 Nginx 配置目录，并将证书路径改成服务器实际路径；先执行 `nginx -t`，成功后再 reload。模板中的 Basic Auth 可按现有入口策略保留，应用本身还会单独校验 Qi-Rui 密码。

4. 在服务器确认服务、版本和入口：

   ```bash
   sudo systemctl status kb.service
   sudo /usr/bin/python3 /opt/kb/app/deploy/healthcheck.py --version 2.0.0
   sudo journalctl -u kb.service -n 80 --no-pager
   ```

   浏览器打开 HTTPS 地址，以第 1 步设置的密码登录。服务端不会输出密码或签名密钥。

AI 为可选项。要启用 OpenAI 兼容接口，将提供商密钥写入 `/etc/kb/ai.token` 并设置 `0600` 权限；模型地址和名称分别使用 `KB_AI_BASE`、`KB_AI_MODEL`。当前 systemd unit 默认使用代码内的 DeepSeek 兼容地址和模型名。配置后运行低 token 连通性检查：

```bash
sudo install -m 0600 /dev/null /etc/kb/ai.token
sudoedit /etc/kb/ai.token
sudo -u root /usr/bin/python3 /opt/kb/app/bin/kb-ai-smoke.py
```

检查只发送 `Reply with exactly OK.`，不读取或发送 Vault 内容；输出不包含密钥。模型端实际调用需要由部署方提供有效密钥与网络出口。

## 升级和回退

升级使用同一条 `deploy/install.sh` 命令。每个版本放在 `/opt/kb/releases/<版本>-<时间>/`，服务入口 `/opt/kb/app` 指向当前版本。升级前做一次备份；健康检查失败时部署脚本会恢复旧链接和旧 systemd unit。

运行版本由当前发布目录中的 `VERSION` 文件读取；发布时无需再手动修改 systemd unit 中的版本号。

手动回退：

```bash
sudo ls -1dt /opt/kb/releases/*/
sudo ln -s /opt/kb/releases/<旧版本目录名> /opt/kb/app.rollback
sudo mv -Tf /opt/kb/app.rollback /opt/kb/app
sudo install -m 0644 /opt/kb/app/deploy/kb.service /etc/systemd/system/kb.service
sudo systemctl daemon-reload && sudo systemctl restart kb.service
sudo /usr/bin/python3 /opt/kb/app/deploy/healthcheck.py
```

如果回退的是带旧 systemd unit 的历史部署，请从对应发布目录复制其 `deploy/kb.service`。自动升级保留最近三个发布目录。

## 加密备份与恢复

生成一次备份：

```bash
sudo /usr/bin/python3 /opt/kb/app/bin/kb-backup.py
sudo ls -lh /var/backups/kb/qi-rui-*.tar.gz.enc
```

备份内容包括 Markdown Vault、附件、历史版本、回收站和 SQLite 索引。为保证两者处于同一时间点，备份脚本会检查 `kb.service` 状态；若服务正在运行，会先停止，服务收到停止信号后会等待正在处理的请求结束，完成快照后再自动启动。停机时长取决于 Vault 体量和磁盘速度。离线环境可在确认服务已停止后传入 `--no-service-control`。归档采用 AES-256-CBC 加密并用独立 HMAC-SHA256 密钥派生值校验完整性，文件权限为 `0600`；异地保存时也要单独安全保存备份密钥。旧版仅有 OpenSSL 加密、没有 HMAC 的 `.enc` 备份仍可恢复，恢复时会明确提示其完整性未认证。索引缺失时恢复后可从界面触发全量重建。

恢复演练/恢复操作（需要停机）：

```bash
sudo systemctl stop kb.service
sudo /usr/bin/python3 /opt/kb/app/bin/kb-restore.py \
  /var/backups/kb/<选择的备份文件.tar.gz.enc>
sudo systemctl start kb.service
sudo /usr/bin/python3 /opt/kb/app/deploy/healthcheck.py
```

恢复脚本会先校验新格式备份的 HMAC，再解密；随后验证归档路径不越界、SQLite `quick_check` 通过，并把恢复前的 Vault、索引和 WAL/SHM 文件以 `.pre-restore-时间` 留在原目录。若演练恢复，请先制作当前备份；演练结束可按同一流程恢复该备份。

每日定时备份：

```bash
sudo cp /opt/kb/app/deploy/kb-backup.service /etc/systemd/system/
sudo cp /opt/kb/app/deploy/kb-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now kb-backup.timer
sudo systemctl list-timers kb-backup.timer
```

GitHub 的 tag 发布工作流会先用 Python 3.9 运行现有单元测试，通过后才生成发布归档。

## 运维检查

```bash
sudo systemctl is-active kb.service
sudo /usr/bin/python3 /opt/kb/app/server/main.py --check-config
sudo /usr/bin/python3 /opt/kb/app/deploy/healthcheck.py
sudo journalctl -u kb.service --since today --no-pager
```

会话密钥至少 32 字节，且密码/密钥文件权限需为 `0600`。启动预检失败时服务会拒绝启动；不会再使用固定默认签名密钥。
