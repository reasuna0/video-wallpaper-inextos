# 视频壁纸插件 / Video Wallpaper Plugin

针对 iNextOS 软路由系统的视频壁纸插件，为登录页面设置动态视频背景。
![登录页视频壁纸效果](images/login-video-wallpaper.png)


![桌面壁纸效果](images/desktop-video-wallpaper.png)

Video wallpaper plugin for iNextOS / RoceOS router systems, sets a dynamic video background for the login page.

[![Version](https://img.shields.io/badge/version-v1.10.1-blue)](https://github.com/reasuna0/video-wallpaper-inextos/releases)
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
1. 从 [Releases](https://github.com/reasuna0/video-wallpaper-inextos/releases) 下载最新安装包（`video-wallpaper-inextos-v1.10.1.tar.gz`）
2. 将安装包上传到软路由
3. 解压并安装（安装包是平铺结构，先建目录再解压）：
   ```bash
   mkdir -p /tmp/vw-install && cd /tmp/vw-install
   tar -xzf video-wallpaper-inextos-v1.10.1.tar.gz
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
1. Download the latest package from [Releases](https://github.com/reasuna0/video-wallpaper-inextos/releases) (`video-wallpaper-inextos-v1.10.1.tar.gz`)
2. Upload the package to your router
3. Extract and install (the tarball is flat, so create a directory first):
   ```bash
   mkdir -p /tmp/vw-install && cd /tmp/vw-install
   tar -xzf video-wallpaper-inextos-v1.10.1.tar.gz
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

- **开放 API 提醒**：`/api/status`（仅壁纸状态 4 字段）、`/api/whoami`、`/api/thumb` 免认证，供登录页壁纸轮询使用；视频清单 `/api/videos` 与所有管理操作均需登录。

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
- 系统更新后壁纸自动恢复（watchdog 自愈），无需重新设置 / Wallpaper auto-recovers after system updates (watchdog self-healing)
- v1.10.0 起升级无需重新 Enable：旧注入自动兼容，系统更新覆盖页面后也会自动重注入 / Since v1.10.0 no re-Enable needed after upgrade or OTA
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

## 更新日志 / Changelog

各版本的详细更新内容统一发布在 [Releases](https://github.com/reasuna0/video-wallpaper-inextos/releases)，README 不再罗列。

---

## License

MIT — see [LICENSE](LICENSE)
