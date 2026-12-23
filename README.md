## v1.10.0 更新说明 / Changelog

**新功能 / New Features:**

1. **系统更新自愈（真正落地）**：新增 watchdog 守护线程，每 30 秒自检一次（`VW_WATCHDOG_INTERVAL` 可调）。iNextOS 系统更新覆盖 `index.html` 或清掉 `assets/wallpapers` 符号链接后，只要配置仍是启用状态，壁纸会自动重新注入，无需再手动点 Enable；服务启动时也会立即自检一次。
2. **注入标记化**：注入内容用 `<!-- video-wallpaper:start/end -->` 标记包裹，CSS 带 `id="video-wallpaper-style"`，可被精确剥离与重注入。

**修复 / Bug Fixes:**

3. **修复双重注入**：`index.html.bak` 缺失时，旧版会把已注入的页面当作原始页面再注入一次；现在会先剥离旧注入（兼容 v1.9.x 无标记格式）恢复原始页面并重建备份。
4. **修复带属性 body 注入失效**：`<body>` 改为正则匹配，OTA 后即使变成 `<body class="...">` 也能正常注入；找不到 body 标签时拒绝写入，避免产出坏页面。
5. **Disable 无备份也能恢复**：备份缺失时直接剥离注入还原页面，不再静默失败。
6. 注入/还原操作加锁，避免并发 Enable/Disable 与 watchdog 互相竞争。

**测试 / Tests:** 新增 `tests/test_selfheal.py`（13 项：幂等注入、旧格式兼容、OTA 覆盖自愈、备份更新等）。

**升级步骤 / Upgrade:** 重新解压安装包 → `bash install.sh` → 重启容器后 watchdog 自动接管。

---

## v1.9.1 更新说明 / Changelog

**安全修复 / Security Fixes:**

1. **存储型 XSS**：视频文件名/目录名拼入 `innerHTML` 前统一 `escapeHtml` 转义。恶意文件名（如 `<img src=x onerror=...>.mp4`）不再能在管理员浏览器中执行脚本。
2. **登录限流锁死全员**：限流键改用真实客户端 IP；仅当请求来自本机 nginx 反代（loopback）时才信任 `X-Real-IP`。修复反代后所有人共享 `127.0.0.1` 导致任意人输错 5 次全员被锁的问题，同时直连 8686 伪造该头也无法绕过限流。
3. **路径注入**：`/api/select`、`/api/enable` 的 video 参数补上 `basename` 校验（与 delete/thumb 一致），拒绝 `../` 穿越经符号链接读取视频目录之外的文件。
4. **信息泄露收紧**：公开 `/api/status` 只返回壁纸轮询必需的 4 个字段；视频清单与目录路径移到需登录的 `/api/videos`。CORS 从 `*` 收紧为仅允许路由器主站同源主机名（http/https 默认端口）。

**其他 / Other:**

5. 版本号统一由 `VERSION` 常量注入（修复应用图标注册写死 `1.6` 的问题）。
6. 可测化：`VW_PORT` / `VW_APP_DIR` / `VW_WWW_DIR` / `VW_WHITELIST_FILE` / `VW_ROCEOS_DB` 环境变量可覆盖路径与端口（默认值不变），支持隔离 dev 实例。
7. 新增 `tests/test_security.py`（15 项回归测试）。

**升级步骤 / Upgrade:** 重新解压安装包 → `bash install.sh`。已启用壁纸无需重新设置。

---

## v1.9.0 更新说明 / Changelog

**变更 / Changes:**

1. **账号配置不再内置**：`install.sh` 不写死任何后台账号，首次安装询问插件自己的登录用户名（默认 `admin`，可用字母、数字和 `_ . -`）和密码；已有 `auth.json` 时只提示现有账号、问是否重设。
   **应用商店同步默认执行**：安装结束询问一次 **iNextOS（软路由）登录账号和密码**（与插件账号无关），仅用于换取一次性 accessToken；失败不中断安装（最多 3 次，登录失败后按提示输入 `captcha.png` 里的验证码），`--no-sync` 可跳过，`ROCEOS_TOKEN` 可直接带 token。
2. **管理端凭据文件**：`auth.json` 首次启动自动生成，权限 `0600`，写入改为临时文件原子替换，避免半写损坏。
3. **凭据存储**：PBKDF2-HMAC-SHA256，26 万次迭代，每条记录独立随机盐。
4. **会话管理**：登录态改为服务端记录过期时间，24 小时自动失效；修改账号后其他设备的登录态立即作废。
5. **登录保护**：同一 IP 连续 5 次失败后锁定 5 分钟；登录后的跳转地址限制为站内路径。
6. **统一示例 MAC**：界面占位改用文档保留地址 `aa:bb:cc:dd:ee:ff`。

**其他改进 / Other Changes:**

7. `docker-compose.yml` 采用 `network_mode: host`（`/api/whoami` 读取 ARP 表所必需），挂载仅保留程序目录、`/opt/roceos/www`、`/opt/roceos/data`、`/mnt`、`/tmp`。
8. 上传接口需登录后调用；单文件上限 10GB，JSON 请求体上限 8MB（超限返回 413）。
9. 整理 `install.sh` 注释编码，版本号统一由 `VERSION` 变量注入。
10. 仓库根目录补充 `LICENSE`（MIT）与 `.gitignore`。

**升级步骤 / Upgrade:** 重新解压安装包 → `bash install.sh` → `docker logs video-wallpaper` 查看初始管理凭据。

---

## v1.8.0 更新说明 / Changelog

**新功能 / New Features:**
1. **MAC 白名单壁纸逻辑**：白名单内的 MAC 地址访问时显示视频壁纸，其他设备显示风景图。不再按内网/公网 IP 判断，纯 MAC 判断，无论用内网 IP 还是域名访问都一致。
2. **白名单管理页面**：访问 `/admin/whitelist` 可查看当前连接设备的 IP/MAC、白名单状态，并手动添加/删除 MAC。
3. **管理端登录验证**：所有管理页面和 API 需要登录。登录页 `/login`，修改密码 `/settings`。Cookie 会话认证（24小时有效期）。初始账号在首次启动时随机生成，见 `docker logs video-wallpaper`。
4. **公开 API（免认证）**：`/api/status`、`/api/videos`、`/api/whoami`、`/api/thumb` 供主页面壁纸轮询使用，无需登录。
5. **whoami 接口**：通过 `/proc/net/arp` 查询客户端 MAC，需配合 nginx 反代 `X-Real-IP` 和 `network_mode: host`。

**部署注意：**
- 需要 `network_mode: host` 才能读取宿主机 ARP 表
- nginx 需加 `location = /api/whoami { proxy_pass http://127.0.0.1:8686; proxy_set_header X-Real-IP $remote_addr; }`
- 白名单文件：`/opt/roceos/whitelist-macs.txt`（每行一个 MAC）
- 凭据文件：`/opt/video-wallpaper/auth.json`（首次运行自动生成随机口令）

---

## v1.7.5 更新说明 / Changelog

**修复 / Bug Fixes:**
1. **修复登录页视频壁纸不显示（视频每秒重载、永远播不出画面）**：静态 `<video>` 的 src 用 Python `quote()` 编码（括号转义为 `%28%29`），而页面 1 秒轮询脚本用 JS `encodeURIComponent`（括号不编码），两者比较恒不相等，导致每秒触发一次 `video.load()` 重载，视频永远加载不出画面。改为记忆变量 `curVideo`，仅当配置的视频路径真正变化时才重载视频。
2. **修复视频壁纸被登录页渐变背景遮挡**：登录页 `#root` 创建独立层叠上下文盖住视频层，且内部登录背景组件（不透明蓝渐变 + 山形波浪）完全遮住视频。新增 CSS 规则隐藏该渐变背景层，让视频壁纸完整透出。

**升级后请重启 video-wallpaper 容器，刷新一次登录页即可看到视频壁纸（页面已禁用缓存）。**

---
## v1.7.4 更新说明 / Changelog

**修复 / Bug Fixes:**
1. **修复服务器假死无法访问**：原单线程 HTTPServer 被慢速连接（Slowloris 式攻击）卡死，页面打不开；改用多线程 `ThreadingHTTPServer` 并增加 30 秒请求超时，扫描/慢连接不再影响正常访问

**之前版本的视频需要手动刷新一次页面触发缩略图重新生成。**

---

## v1.7.3 更新说明 / Changelog

**修复 / Bug Fixes:**
1. 修复缩略图生成失败问题：ffmpeg 参数 `-noaccurate_seek` 位置错误，导致所有新上传视频无法生成缩略图
2. 修复特殊字符文件名（如 `#`）无法播放的问题：视频 URL 未做编码，`#` 被浏览器当作锚点截断
3. 缩略图 URL 增加 URL 编码，支持中文、空格、特殊字符文件名

**之前版本的视频需要手动刷新一次页面触发缩略图重新生成。**

---

# 视频壁纸插件 / Video Wallpaper Plugin

针对 iNextOS 软路由系统的视频壁纸插件，为登录页面设置动态视频背景。
![登录页视频壁纸效果](images/login-video-wallpaper.png)


![桌面壁纸效果](images/desktop-video-wallpaper.png)

Video wallpaper plugin for iNextOS / RoceOS router systems, sets a dynamic video background for the login page.

[![Version](https://img.shields.io/badge/version-v1.10.0-blue)](https://github.com/reasuna0/video-wallpaper-inextos/releases)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-iNextOS%2FRoceOS-orange)]()

---

## 功能特性 / Features

### 中文
- ✅ **实时切换壁纸**：在管理页面点击视频后，登录页面壁纸立即自动切换，无需手动刷新页面
- ✅ **视频封面缩略图**：每个视频自动生成第一帧预览图，一目了然（3线程并发生成）
- ✅ **自定义视频目录**：支持浏览和选择任意目录，可新建文件夹
- ✅ **上传与转码**：MP4/WebM/OGG 直接播放，其他格式自动转码，带进度条，失败自动清理
- ✅ **透明度调节**：拖动滑块实时调整视频透明度
- ✅ **静音开关**：一键切换视频声音
- ✅ **桌面快捷方式**：安装后自动在系统桌面创建图标
- ✅ **系统更新自愈**：系统更新后壁纸配置自动保留，无需重新设置
- ✅ **跨域支持**：CORS 头已配置，路由器主页面可正常调用 API

### English
- ✅ **Live Wallpaper Switch**: Click a video in the manager, wallpaper changes instantly — no page refresh needed
- ✅ **Video Thumbnails**: Auto-generates first-frame preview for each video (3-thread parallel)
- ✅ **Custom Video Directory**: Browse and select any directory, create new folders
- ✅ **Upload & Transcode**: MP4/WebM/OGG direct play; other formats auto-transcode with progress bar, auto-cleanup on failure
- ✅ **Opacity Control**: Drag slider to adjust video opacity in real time
- ✅ **Mute Toggle**: One-click switch for video audio
- ✅ **Desktop Shortcut**: Auto-creates icon on system desktop after install
- ✅ **Auto Recovery**: Wallpaper config persists after system updates
- ✅ **CORS Support**: Cross-origin API calls from router main page work out of the box

---

## 安装 / Installation

### 中文
1. 从 [Releases](https://github.com/reasuna0/video-wallpaper-inextos/releases) 下载最新安装包（`video-wallpaper-inextos-v1.10.0.tar.gz`）
2. 将安装包上传到软路由
3. 解压并安装（安装包是平铺结构，先建目录再解压）：
   ```bash
   mkdir -p /tmp/vw-install && cd /tmp/vw-install
   tar -xzf video-wallpaper-inextos-v1.10.0.tar.gz
   bash install.sh
   ```
4. 安装过程中只需设置插件自己的**登录用户名**（直接回车用 `admin`，可用字母、数字和 `_ . -`）和**登录密码**（至少 8 位，输入两次；直接回车则自动随机生成）。这是插件的账号，与 iNextOS 的登录账号无关。安装最后还会问一次 **iNextOS（软路由）的登录账号和密码**，只用于同步应用商店；不想同步就用 `bash install.sh --no-sync`。
5. 已安装过、`/opt/video-wallpaper/auth.json` 已存在时，脚本会打印现有**登录账号**并问是否重设密码，回车即保持原密码；确实忘了可以 `rm -f /opt/video-wallpaper/auth.json` 后重跑。
6. 安装完成后，桌面会自动创建快捷方式，登录页 `http://192.168.100.1/apps/video-wallpaper/` 用刚设的账号 + 密码登录（直连端口 `http://192.168.100.1:8686` 也能用）
7. 如果第 4 步选择了随机生成，口令可这样查看：
   ```bash
   docker logs video-wallpaper | grep "admin credentials"
   ```

> 安装结束会自动同步到 iNextOS 应用商店：脚本先问一次 **iNextOS（软路由）登录账号和密码**（这是软路由后台的账号，不是插件的账号），只用于换取一次性 token，不修改任何密码。同步失败（账号密码不对、接口不可达、启用了两步验证等）只会跳过同步并说明原因，**不会中断安装**，插件照常可用。加 `--no-sync` 可跳过，`ROCEOS_TOKEN=...` 可直接带 token。
>
> 若账号或密码输错，iNextOS 会开始要求验证码：脚本会调 `/api/v1/auth/captcha` 把图存成安装目录下的 `captcha.png`，你在 Windows 里打开它、把字符输进来即可继续（共 3 次机会）。

### English
1. Download the latest package from [Releases](https://github.com/reasuna0/video-wallpaper-inextos/releases) (`video-wallpaper-inextos-v1.10.0.tar.gz`)
2. Upload the package to your router
3. Extract and install (the tarball is flat, so create a directory first):
   ```bash
   mkdir -p /tmp/vw-install && cd /tmp/vw-install
   tar -xzf video-wallpaper-inextos-v1.10.0.tar.gz
   bash install.sh
   ```
4. The installer asks for the plugin's own **login name** (Enter for `admin`; letters, digits and `_ . -` only) and **password** (min 8 chars, entered twice; press Enter to generate a random one). This is the plugin's account, unrelated to your iNextOS login. At the end it also asks once for the **iNextOS (router) login name and password**, used only for the app-store sync; run `bash install.sh --no-sync` if you don't want that.
5. If `/opt/video-wallpaper/auth.json` already exists, the installer prints the current **login name** and asks whether to reset the password; press Enter to keep it. If you really forgot it, `rm -f /opt/video-wallpaper/auth.json` and re-run.
6. A desktop shortcut is created automatically; log in at `http://192.168.100.1/apps/video-wallpaper/` with that account and password (the direct port `http://192.168.100.1:8686` also works)
7. If you let it generate a random password, read it with:
   ```bash
   docker logs video-wallpaper | grep "admin credentials"
   ```

> The installer syncs the app entry to the iNextOS app store automatically at the end: it asks once for the **iNextOS (router) login name and password** - that is the router account, not the plugin account - only to obtain a one-off token, and changes no password. A failed sync (wrong credentials, endpoint unreachable, 2FA enabled) only skips the sync and says why; **the install is never aborted** and the plugin keeps working. Add `--no-sync` to skip it, or pass `ROCEOS_TOKEN=...` to reuse a token.
>
> If a login attempt fails, iNextOS starts asking for a captcha: the script fetches `/api/v1/auth/captcha`, saves the image as `captcha.png` in the install directory, and you type the characters from it (3 tries in total).

---

## 安全说明 / Security

- **初始口令**：首次安装时由 `install.sh` 提示设置，只保存加盐哈希到 `/opt/video-wallpaper/auth.json`；选择随机生成时会在首次登录后打印到容器日志。已有 `auth.json` 时重装不会覆盖原密码（会显示账号并提供重设选项），忘记可 `rm -f /opt/video-wallpaper/auth.json` 后重跑 `install.sh`。
- **口令存储**：PBKDF2-HMAC-SHA256，26 万次迭代 + 每条 16 字节随机盐，不保存口令原文；`auth.json` 权限 `0600`。
- **登录凭据文件**：`auth.json` 与 `.env` 已列入 `.gitignore`，不随仓库或安装包分发；`install.sh` 的应用商店同步只把账号/口令放在环境变量里传给一次登录请求，不落盘、不进命令行参数。
- **可选环境变量 / Optional env vars**

  | 变量 | 默认 | 说明 |
  |---|---|---|
  | `VW_ADMIN_USER` | `admin` | 初始管理账号；设置后安装时不再询问用户名（仅在 auth.json 不存在时生效） |
  | `VW_ADMIN_PASSWORD` | 随机 | 初始管理口令；不设则随机生成并打印日志 |
  | `ROCEOS_ADMIN_USER` | 空 | iNextOS 后台账号（仅用于应用商店同步，设了就不再询问） |
  | `ROCEOS_ADMIN_PASS` | 空 | iNextOS 后台口令；设为空则安装时交互输入 |
  | `ROCEOS_TOKEN` | 空 | 直接给一个后台 accessToken 做同步，跳过账号密码与验证码 |

- **开放 API 提醒**：`/api/status`、`/api/videos`、`/api/whoami`、`/api/thumb` 免认证，仅暴露壁纸列表与文件读取，不涉及管理操作。

---

## 使用 / Usage

### 访问地址 / Access
- 管理页面 / Manager: `http://192.168.100.1/apps/video-wallpaper/`（直连 `:8686` 亦可 / direct `:8686` also works）
- 桌面快捷方式 / Desktop shortcut: 自动创建 / auto-created

### 操作步骤 / Steps

| 操作 / Action | 说明 / Description |
|---|---|
| 启用壁纸 / Enable | 点击 "Enable" 按钮开启视频壁纸 / Click "Enable" to activate |
| 选择视频 / Select Video | 点击视频列表中的任意视频，壁纸实时切换 / Click any video, wallpaper switches in real time |
| 调整透明度 / Opacity | 拖动 Opacity 滑块 / Drag the Opacity slider |
| 静音开关 / Mute | 勾选/取消 Mute 复选框 / Check/uncheck the Mute checkbox |
| 上传视频 / Upload | 拖拽或点击上传区域，支持自动转码 / Drag & drop or click upload area |
| 删除视频 / Delete | 选中视频后点击 "Delete Selected" / Select video and click "Delete Selected" |
| 自定义目录 / Custom Path | 在 Video Directory 中修改路径，支持浏览和新建文件夹 / Modify path in Video Directory |

---

## 视频目录 / Video Directory

- 默认目录 / Default: `/opt/video-wallpaper/videos`
- 可自定义为任意路径 / Customizable to any path (e.g., `/mnt/sata6-1/wallpapers`)
- 更改路径不会删除已有视频 / Changing path does not delete existing videos
- 若要换到其他挂载点，请在 `docker-compose.yml` 的 `volumes` 中补上对应宿主目录 / Add the host path to `volumes` if you switch to another mount point

---

## 卸载 / Uninstall

```bash
bash uninstall.sh
```

---

## 注意事项 / Notes

- 首次安装需要构建 Docker 镜像（约 1-2 分钟）/ First install builds a Docker image (~1-2 minutes)
- 视频文件最大支持 10GB / Max file size: 10GB
- 转码过程中会显示进度条，失败自动删除原文件并提示 / Transcoding shows progress bar; failed files are auto-deleted
- 系统更新后壁纸配置自动保留 / Wallpaper config persists after system updates
- 重新安装或更新后，需先 Disable 再 Enable 一次壁纸，让新脚本注入 / After reinstall/update, Disable then Enable once to inject new scripts
- 容器使用 `network_mode: host`，端口 8686 直接由宿主提供 / The container uses host networking, port 8686 is served by the host

---

## 技术架构 / Architecture

```
┌─────────────────────────────────────────┐
│  Router Login Page (port 80)            │
│  ┌───────────────────────────────────┐  │
│  │  <video id="video-bg">            │  │
│  │  Live update script (1s polling) │  │
│  └───────────────────────────────────┘  │
│                    │                    │
│                    ▼  fetch()           │
│  Video Wallpaper Service (port 8686)    │
│  ┌───────────────────────────────────┐  │
│  │  Python HTTP Server               │  │
│  │  - /api/status                    │  │
│  │  - /api/select                    │  │
│  │  - /api/thumb                     │  │
│  │  - /api/upload                    │  │
│  │  - Transcode worker (ffmpeg)      │  │
│  │  - Thumbnail worker (3 threads)   │  │
│  └───────────────────────────────────┘  │
└─────────────────────────────────────────┘
```

---

## License

MIT — see [LICENSE](LICENSE)
