# ops-kb 安全现状评估与加固方案

评估时间：2026-11-11。范围：公网入口（8443）、应用认证、静态数据与备份、AI 外发。

## 一、现状（改造前，全部为实测）

| # | 位置 | 问题 | 影响 |
|---|------|------|------|
| 1 | `ss -lntp` | 8443 监听 0.0.0.0，nginx 前面无任何 WAF/网关；`iptables -S` 为 `-P INPUT ACCEPT`、fail2ban inactive | 登录接口对全网开放，只靠阿里云安全组 |
| 2 | `openssl s_client -connect 47.108.171.0:8443` | 自签证书（CN=47.108.171.0，Mall Lab CA），TLS 1.2/1.3 | 浏览器提示不安全，用户会习惯性点继续 → 公共 Wi-Fi 下可被中间人接管会话 |
| 3 | `server/main.py:209` | `given != want` 明文比对，无任何限速/锁定 | 密码可被在线爆破；响应时间差可侧信道推断 |
| 4 | `server/main.py:220` | `Set-Cookie` 缺 `Secure` | 任何一次明文 HTTP 请求都会带上会话 cookie |
| 5 | 无 TOTP | 单因子（一个密码） | 密码一旦泄露（截图/输入法/肩窥/复用）即全库失守 |
| 6 | nginx | 无 `X-Content-Type-Options`、`X-Frame-Options`、`Referrer-Policy`、CSP | 点击劫持、MIME 嗅探、外链 Referer 泄露访问路径 |
| 7 | `ls -ld /srv/kb-vault` → `755` | 全库明文、任何本地进程可读 | 同机 Docker 容器/被入侵的子服务可直接捞库 |
| 8 | `/var/backups/kb/*.tar.gz` 600 root，未加密，14 份约 17MB | 备份是明文全文 | 磁盘快照、救援模式、异地拷贝、误传即整库泄露 |
| 9 | `ai/ask.py:79` | 相关段落脱敏后发往 DeepSeek | 非规则化的敏感业务描述会离开边界，且用户看不到发了多少 |
| 10 | `static/md.js:13-21` | 链接协议白名单（http/https/mailto/锚点），原始 HTML 转义 | XSS 面已经很小（这条是现状的**优点**，勿回退） |

补充结论：`/api/wechat/ingest` 用静态 `X-KB-Token`（`/etc/kb/ingest.token`）做鉴权、CORS 只放行 mp.weixin.qq.com，只能写不能读；风险等级中，不在本轮改动范围内（token 泄露 = 被塞垃圾笔记，不泄露已有内容）。

## 二、本轮要做的（用户已选）

1. **认证**（执行者 A）：密码 + TOTP（RFC 6238，HMAC-SHA1/30s/6 位/±1 窗口）、同一 IP 10 分钟 5 次失败封 15 分钟（429 + Retry-After）、全局 20 次兜底、`hmac.compare_digest` 比对、cookie 加 `Secure`、`POST /api/logout`、10 个一次性恢复码、`POST /api/admin/ai-enabled` 总开关路由。未配置 TOTP 时保持「只验密码」以免自锁，登录后进 `/api/totp/setup` 扫码启用。
2. **AI 外发治理**（执行者 B）：脱敏规则扩充到 AccessKey/私钥块/JWT/Bearer/Cookie/键值口令/邮箱/身份证/银行卡/长十六进制/URL query；每次调用返回 `sent_chars`（脱敏后真实送出字符数）并在面板显示；`/etc/kb/ai.disabled` 或环境变量 `KB_AI_DISABLED=1` 时全部 `/api/ai/*` 返回 503。
3. **主机侧**（执行者 C）：nginx 安全头 + CSP、`/api/login` 单独 location 限速（`limit_req_status 429`）、`chmod 700 /srv/kb-vault`、备份改 `openssl enc -aes-256-cbc -pbkdf2 -iter 200000`（密钥 `/etc/kb/backup.key` 600）、保留 14 份、做一次真实解包演练、开发机 `rsync` 拉取密文做异地副本。

## 三、还没解决（需要进一步条件或后续轮次）

- **入口仍对公网直连**：用户暂无域名，Cloudflare Tunnel 只能等域名就绪再上（见第四节）。在此之前缓解手段是 §二 的限速 + TOTP。
- **在线库仍是明文**（搜索需要）：防的是「离开这台机器的副本」，防不了 root/物理访问。要防后者需要 gocryptfs/LUKS，代价是每次重启人工解锁，与「随时可查」冲突，用户已明确不选。
- **模型侧留存**：DeepSeek 是否留存请求无法由我们控制，只能减少外发量（sent_chars 可见 + 一键关闭）。
- **HSTS 不适用**：站点按 IP 访问时浏览器忽略 HSTS；换域名后由 Cloudflare 侧下发。
- **/api/wechat/ingest 的静态 token**：建议后续改成带过期的签名 token（本轮未做）。

## 四、Cloudflare Tunnel 接入手册（域名就绪后执行，约 10 分钟）

前提：域名 NS 已托管在 Cloudflare（免费版即可）。

1. 跳板机安装 cloudflared（Rocky 9 / x86_64）：

   ```bash
   curl -L -o /tmp/cloudflared.rpm https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-x86_64.rpm
   rpm -ivh /tmp/cloudflared.rpm && cloudflared --version
   ```

2. 创建隧道并登录授权（需要在有浏览器的机器上完成一次）：

   ```bash
   cloudflared tunnel login                 # 浏览器里选 zone，写 ~/.cloudflared/cert.pem
   cloudflared tunnel create ops-kb         # 生成 <UUID>.json 凭据
   cloudflared tunnel route dns ops-kb kb.example.com
   ```

3. 配置 `/etc/cloudflared/config.yml`：

   ```yaml
   tunnel: <UUID>
   credentials-file: /root/.cloudflared/<UUID>.json
   ingress:
     - hostname: kb.example.com
       service: https://127.0.0.1:8443
       originRequest:
         noTLSVerify: true        # 源站仍是自签证书，隧道内已加密
     - service: http_status:404
   ```

4. 安装为服务并启动：

   ```bash
   cloudflared service install && systemctl enable --now cloudflared
   systemctl status cloudflared --no-pager | head -5
   ```

5. Cloudflare Zero Trust → Access → Applications 新建 Self-hosted 应用（域名 kb.example.com），策略 Allow 指定邮箱 + One-time PIN；这样未通过 CF 身份验证的请求根本到不了跳板机。

6. **验收通过后**才收公网口：把 kb.conf 的 `listen 8443 ssl;` 改成 `listen 127.0.0.1:8443 ssl;`，`nginx -t && systemctl reload nginx`，再从外网 `curl -k https://47.108.171.0:8443` 应当超时/拒绝。回滚：改回 0.0.0.0 后 reload。

7. 收口之后建议关闭阿里云安全组里的 8443 入方向，仅保留 22（或同样收进 Tunnel）。

## 五、日常操作

- 启用 TOTP：登录后 `curl -X POST .../api/totp/setup`（或后续加一个设置页）→ 拿到 secret 与 otpauth:// → 用 Authenticator 手动添加 → `POST /api/totp/enable {code}`。恢复码请离线保存。
- 关闭 AI：`POST /api/admin/ai-enabled {enabled:false}`，或 `touch /etc/kb/ai.disabled`；恢复删除该文件即可。
- 备份校验：`openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass file:/etc/kb/backup.key -in <file>.enc | tar tz | head`。
- 会话吊销（怀疑泄露）：`systemctl restart kb.service` 会清空内存限速状态；换 `session.secret` 可让所有现存 cookie 立即失效：`openssl rand -hex 32 > /etc/kb/session.secret && systemctl restart kb.service`。

## 实施记录（2026-11-11 上线）

### 已部署
- 认证：密码 + 可选 TOTP（RFC 6238，±1 窗口）、10 个一次性恢复码（只存 sha256）、同 IP 10 分钟 5 次失败封 15 分钟、全局 20 次兜底、`hmac.compare_digest`、cookie 加 `Secure`、`/api/logout`。
- AI 外发：脱敏规则扩充（私钥块 / AK / JWT / Bearer / Cookie / 键值口令 / 邮箱 / 身份证 / 银行卡 / 长十六进制 / URL query），响应带 `sent_chars`，`/api/admin/ai-enabled` 一键总开关。
- 传输与来源：nginx 五个安全头 + CSP、`/api/login` 限速（12r/m, burst 6）、`/srv/kb-vault` 700、备份 AES-256 加密（`/etc/kb/backup.key`）+ 开发机异地副本（每日 04:15 拉取）。
- 检索：宽匹配加实词闸门（`_solid_terms`），「OceanBase 创建租户」这类问句由错命中改为命中正确条目（score 7.92）。

### 路径修正（systemd `ProtectSystem=strict` 下 /etc/kb 只读）
- 可写运行态一律放 `/var/lib/kb`：`ai.disabled`（AI 总开关）、`totp.secret` / `totp.pending` / `totp.recovery`。
- `/etc/kb` 只保留启动期只读密钥：`app.password`、`session.secret`、`ai.token`、`ingest.token`、`backup.key`。

### 开启二次验证（一次性，恢复码务必抄到密码管理器）
```bash
# 1) 登录拿 cookie
curl -sk -c /tmp/ck -X POST https://127.0.0.1:8443/api/login \
  -H 'Content-Type: application/json' -d '{"password":"<你的密码>"}'
# 2) 取密钥 + 10 个恢复码（只在此刻返回一次）
curl -sk -b /tmp/ck -X POST https://127.0.0.1:8443/api/totp/setup -d '{}'
# 3) 用认证器扫码或手输 secret，再用当前 6 位码启用
curl -sk -b /tmp/ck -X POST https://127.0.0.1:8443/api/totp/enable \
  -H 'Content-Type: application/json' -d '{"code":"123456"}'
# 关闭（需密码）
curl -sk -b /tmp/ck -X POST https://127.0.0.1:8443/api/totp/disable \
  -H 'Content-Type: application/json' -d '{"password":"<你的密码>"}'
```

登录框的「验证码」留空即单密码登录；启用后必须填 6 位码或 `XXXX-XXXX` 恢复码。

### 域名与证书现状（2026-11-11）
- `www.master.hk.cn` 已解析到 47.108.171.0，阿里云 SSL 证书已签发：DigiCert DV，SAN 含 `www.master.hk.cn` / `master.hk.cn`，有效期 2026-11-11 → **2027-02-08**，已装到 443 vhost（`/etc/nginx/ssl/master-new/`，fullchain 与 key 模数一致）。
- **但公网仍不可达**：阿里云按未备案域名拦截 —— 80 端口 10/10 返回 403 `Non-compliance ICP Filing`（`Server: Beaver`），443/8443 带该 SNI 直接 RST。证书本身没问题，是准入问题。
- 因此 8443（IP + 自签，CN 与 IP 匹配）仍是唯一公网入口；443 的 vhost 目前只在本机/内网可用，等备案或改用 Cloudflare 隧道后即可对外。
- 证书 2027-02-08 到期：确认阿里云证书服务是否自动续签，否则到期前 30 天重签并覆盖 `master-new/{fullchain,key}.pem` 后 reload。

## 收口记录：8443 只监听回环（2026-11-11 晚）

- 变更：`/etc/nginx/conf.d/kb.conf:3` `listen 8443 ssl;` → `listen 127.0.0.1:8443 ssl;`（备份 `kb.conf.bak-close8443`）。
- **坑**：改完 `nginx -s reload` 不生效，error.log 报 `bind() to 127.0.0.1:8443 failed (98: Address already in use)` —— 旧监听是 `0.0.0.0:8443`，新监听要绑同一端口，nginx 先绑新再关旧，必然冲突。必须 `systemctl restart nginx`（约 1 秒中断），不是 reload。
- 验收：`ss -lntp | grep 8443` → `127.0.0.1:8443`；公网 `curl https://47.108.171.0:8443` → `Connection refused`；`https://www.master.hk.cn` → 200；`http://` → 301。
- 现在唯一公网入口是 443（DigiCert 正式证书 + HSTS + CSP）。8443 仅本机可用，需要时 `ssh -L 8443:127.0.0.1:8443 aliyun` 走隧道访问。
- 回滚：把该行改回 `listen 8443 ssl;` 再 `systemctl restart nginx`。

### 同时修掉的回归：书签「一键入库」被会话鉴权挡住
- 现象：`POST /api/wechat/ingest` 无 cookie → 401「未登录」，而书签在 mp.weixin.qq.com 上运行根本没有本会话 cookie。核对备份包确认**改造前就是这个状态**（老 `_kb_needs_auth` 也没有豁免），不是本轮引入。
- 修法：`server/main.py::_kb_needs_auth` 增加豁免 `if path == "/api/wechat/ingest": return False`，该路径仍由 `wechat/ingest.py` 校验 `X-KB-Token`（`hmac.compare_digest`）。
- 验收：无 token → 401 `token 无效`；错 token → 401；对 token（经 443）→ **201** 并建条目；`OPTIONS` → 204 + `Access-Control-Allow-Origin: https://mp.weixin.qq.com`。