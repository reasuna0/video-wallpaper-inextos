#!/usr/bin/env python3
import os
from urllib.parse import quote
import subprocess
import threading
import re
import time
import json
import shutil
import base64
import sqlite3
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

VERSION = "1.10.3"

# 路径/端口支持环境变量覆盖（默认值与历史版本一致），便于隔离的 dev 实例与自动化测试
WWW_DIR = os.environ.get("VW_WWW_DIR", "/opt/roceos/www")
INDEX_FILE = os.path.join(WWW_DIR, "index.html")
BACKUP_FILE = os.path.join(WWW_DIR, "index.html.bak")
APP_DIR = os.environ.get("VW_APP_DIR", "/opt/video-wallpaper")
DEFAULT_VIDEO_DIR = os.path.join(APP_DIR, "videos")
GLOBAL_CONFIG_FILE = os.path.join(APP_DIR, "config.json")
WHITELIST_FILE = os.environ.get("VW_WHITELIST_FILE", "/opt/roceos/whitelist-macs.txt")
ROCEOS_DB = os.environ.get("VW_ROCEOS_DB", "/opt/roceos/data/roceos.db")

def get_video_dir():
    config = load_global_config()
    return config.get("video_dir", DEFAULT_VIDEO_DIR)

def load_global_config():
    if os.path.exists(GLOBAL_CONFIG_FILE):
        with open(GLOBAL_CONFIG_FILE, "r") as f:
            return json.load(f)
    return {"video_dir": DEFAULT_VIDEO_DIR}

def save_global_config(config):
    os.makedirs(APP_DIR, exist_ok=True)
    with open(GLOBAL_CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)

def get_config_file():
    return os.path.join(get_video_dir(), ".video-wallpaper-config.json")
SYMLINK_NAME = "assets/wallpapers"
SYMLINK_PATH = os.path.join(WWW_DIR, SYMLINK_NAME)

WHITELIST_ADMIN_HTML = '''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>MAC 白名单管理</title>
<style>
body{font-family:system-ui,sans-serif;background:#1a1a2e;color:#eee;max-width:600px;margin:40px auto;padding:0 20px}
h1{font-size:22px}
.mac-row{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid #333}
.mac-row.mine{background:#1a3a1a;border-radius:4px;padding:8px}
input{background:#222;border:1px solid #555;color:#eee;padding:8px 12px;border-radius:6px;flex:1}
button{background:#4a9eff;border:none;color:#fff;padding:8px 16px;border-radius:6px;cursor:pointer}
button.danger{background:#e74c3c}
button:hover{opacity:.85}
.label{color:#888;font-size:13px;margin-top:16px}
.current{background:#222;padding:12px;border-radius:6px;margin:12px 0}
</style></head><body>
<h1>MAC 白名单管理</h1>
<div class="current">
<div>你的 IP: <b id="ip">...</b></div>
<div>你的 MAC: <b id="mac">...</b></div>
<div>白名单状态: <b id="status">...</b></div>
</div>
<div class="label">当前白名单（局域网设备显示视频壁纸）：</div>
<div id="list"></div>
<div style="margin-top:20px;display:flex;gap:8px">
<input id="mac-input" placeholder="输入 MAC 地址，如 aa:bb:cc:dd:ee:ff">
<button onclick="addMac()">添加</button>
</div>
<script>
function load(){
  fetch('/api/whoami').then(function(r){return r.json()}).then(function(d){
    document.getElementById('ip').textContent=d.ip;
    document.getElementById('mac').textContent=d.mac||'未知';
    if(d.whitelisted){
      document.getElementById('status').innerHTML='<span style="color:#4e4">✅ 已在白名单（视频壁纸）</span>';
    }else{
      document.getElementById('status').innerHTML='<span style="color:#e74c3c">❌ 不在白名单（风景图）</span>';
    }
  }).catch(function(e){
    document.getElementById('ip').textContent='错误: '+e;
  });
  fetch('/api/whitelist').then(function(r){return r.json()}).then(function(d){
    var list=document.getElementById('list');
    list.innerHTML='';
    d.macs.forEach(function(m){
      var row=document.createElement('div');
      row.className='mac-row';
      var myMac=document.getElementById('mac').textContent;
      if(m===myMac) row.className+=' mine';
      var span=document.createElement('span');
      span.style.flex='1';
      span.textContent=m;
      var btn=document.createElement('button');
      btn.className='danger';
      btn.textContent='删除';
      btn.onclick=function(){ removeMac(m); };
      row.appendChild(span);
      row.appendChild(btn);
      list.appendChild(row);
    });
  }).catch(function(e){
    document.getElementById('list').textContent='加载失败: '+e;
  });
}
function addMac(){
  var m=document.getElementById('mac-input').value.trim();
  if(!m) return;
  fetch('/api/whitelist/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mac:m})}).then(load);
  document.getElementById('mac-input').value='';
}
function removeMac(m){
  fetch('/api/whitelist/remove',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mac:m})}).then(load);
}
load();
</script></body></html>'''


import hashlib, secrets, json as _json

AUTH_FILE = os.path.join(APP_DIR, "auth.json")
PBKDF2_ROUNDS = 260000
SESSION_TTL = 86400
SESSIONS = {}                 # token -> 过期时间戳
_SESSIONS_LOCK = threading.Lock()
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_SECONDS = 300
MAX_POST_BODY = 8 * 1024 * 1024     # 单个 JSON/base64 请求体上限
MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024
_LOGIN_FAILS = {}             # ip -> (连续失败次数, 最近一次失败时间)
_FAILS_LOCK = threading.Lock()

def _hash_pw(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ROUNDS).hex()

def _make_record(username, password):
    salt = secrets.token_hex(16)
    return {"username": username, "salt": salt, "password_hash": _hash_pw(password, salt),
            "algo": "pbkdf2_sha256_%d" % PBKDF2_ROUNDS}

def _save_auth(data):
    tmp = AUTH_FILE + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, AUTH_FILE)
    try:
        os.chmod(AUTH_FILE, 0o600)
    except OSError:
        pass

def _new_credential(origin):
    user = os.environ.get("VW_ADMIN_USER", "admin")
    preset = os.environ.get("VW_ADMIN_PASSWORD")
    pw = preset or secrets.token_urlsafe(12)
    data = _make_record(user, pw)
    try:
        _save_auth(data)
    except Exception as e:
        print("[video-wallpaper] cannot write auth file:", e, flush=True)
    if not preset:
        print("[video-wallpaper] %s admin credentials: %s / %s (change it in Settings)"
              % (origin, user, pw), flush=True)
    return data

def _load_auth():
    if not os.path.exists(AUTH_FILE):
        return _new_credential("initial")
    try:
        with open(AUTH_FILE, "r") as f:
            data = json.load(f)
    except Exception:
        data = {}
    if not data.get("salt") or not data.get("password_hash"):
        return _new_credential("current")
    return data

def _check_auth(username, password):
    a = _load_auth()
    if not username or username != a.get("username"):
        return False
    return secrets.compare_digest(_hash_pw(password, a["salt"]), a["password_hash"])

def _session_new():
    token = secrets.token_hex(32)
    now = time.time()
    with _SESSIONS_LOCK:
        for k, exp in list(SESSIONS.items()):
            if exp < now:
                SESSIONS.pop(k, None)
        SESSIONS[token] = now + SESSION_TTL
    return token

def _session_valid(token):
    if not token:
        return False
    with _SESSIONS_LOCK:
        exp = SESSIONS.get(token)
        if not exp:
            return False
        if exp < time.time():
            SESSIONS.pop(token, None)
            return False
        return True

def _session_drop(token):
    if token:
        with _SESSIONS_LOCK:
            SESSIONS.pop(token, None)

def _session_drop_others(token):
    with _SESSIONS_LOCK:
        for k in list(SESSIONS.keys()):
            if k != token:
                SESSIONS.pop(k, None)

def _login_wait(ip):
    with _FAILS_LOCK:
        rec = _LOGIN_FAILS.get(ip)
        if not rec:
            return 0
        count, last = rec
        if time.time() - last > LOGIN_LOCK_SECONDS:
            _LOGIN_FAILS.pop(ip, None)
            return 0
        if count < LOGIN_MAX_FAILS:
            return 0
        return max(1, LOGIN_LOCK_SECONDS - int(time.time() - last))

def _login_fail(ip):
    with _FAILS_LOCK:
        count, last = _LOGIN_FAILS.get(ip, (0, 0))
        if time.time() - last > LOGIN_LOCK_SECONDS:
            count = 0
        _LOGIN_FAILS[ip] = (count + 1, time.time())

def _login_ok(ip):
    with _FAILS_LOCK:
        _LOGIN_FAILS.pop(ip, None)

def _get_session(self):
    cookie = self.headers.get("Cookie", "")
    for part in cookie.split(";"):
        part = part.strip()
        if part.startswith("session="):
            return part[8:]
    return ""

def _is_authed(self):
    return _session_valid(_get_session(self))

LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>登录 - 视频壁纸</title>
<style>
body{font-family:system-ui,sans-serif;background:#1a1a2e;color:#eee;display:flex;justify-content:center;align-items:center;height:100vh;margin:0}
.box{background:#222;padding:30px;border-radius:12px;width:320px}
h2{text-align:center;margin:0 0 20px}
input{width:100%;box-sizing:border-box;padding:10px;margin:8px 0;background:#333;border:1px solid #555;color:#eee;border-radius:6px}
button{width:100%;padding:10px;margin-top:10px;background:#4a9eff;border:none;color:#fff;border-radius:6px;cursor:pointer}
.err{color:#e74c3c;font-size:13px;text-align:center;min-height:18px}
a{color:#888;font-size:13px;text-decoration:none}
</style></head><body>
<div class="box">
<h2>视频壁纸管理</h2>
<div class="err" id="err"></div>
<form method="POST" action="/api/login">
<input type="hidden" name="next" id="nextField">
<input name="username" placeholder="用户名" autocomplete="username" required>
<input name="password" type="password" placeholder="密码" autocomplete="current-password" required>
<button type="submit">登 录</button>
</form>
<div style="text-align:center;margin-top:10px"><a href="/settings">修改密码</a></div>
</div>
<script>
// 如果 URL 带 error 参数，显示错误
if(location.search.indexOf('error=1')>=0){
  document.getElementById('err').textContent='用户名或密码错误';
}
// 从 URL 取 next 参数填进表单
var m = location.search.match(/next=([^&]+)/);
if(m){document.getElementById('nextField').value = decodeURIComponent(m[1]);}
</script></body></html>"""

SETTINGS_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><title>修改密码 - 视频壁纸</title>
<style>
body{font-family:system-ui,sans-serif;background:#1a1a2e;color:#eee;display:flex;justify-content:center;align-items:center;height:100vh;margin:0}
.box{background:#222;padding:30px;border-radius:12px;width:320px}
h2{text-align:center;margin:0 0 20px}
input{width:100%;box-sizing:border-box;padding:10px;margin:8px 0;background:#333;border:1px solid #555;color:#eee;border-radius:6px}
button{width:100%;padding:10px;margin-top:10px;background:#4a9eff;border:none;color:#fff;border-radius:6px;cursor:pointer}
.msg{text-align:center;font-size:13px;min-height:18px;margin-top:8px}
a{color:#888;font-size:13px;text-decoration:none}
</style></head><body>
<div class="box">
<h2>修改密码</h2>
<input id="ou" placeholder="当前用户名">
<input id="op" type="password" placeholder="当前密码">
<input id="nu" placeholder="新用户名（可留空不变）">
<input id="np" type="password" placeholder="新密码">
<button onclick="save()">保存</button>
<div class="msg" id="msg"></div>
<div style="text-align:center;margin-top:10px"><a href="/">返回首页</a></div>
</div>
<script>
function save(){
  var ou=document.getElementById('ou').value;
  var op=document.getElementById('op').value;
  var nu=document.getElementById('nu').value;
  var np=document.getElementById('np').value;
  fetch('/api/change-auth',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({old_username:ou,old_password:op,new_username:nu,new_password:np})})
  .then(function(r){return r.json()})
  .then(function(d){
    document.getElementById('msg').textContent=d.ok?'✅ 已保存':'❌ '+d.error;
    if(d.ok) setTimeout(function(){location.href='/';},1000);
  });
}
</script></body></html>"""

PORT = int(os.environ.get("VW_PORT", "8686"))

VIDEO_BG_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
    <link rel="apple-touch-icon" href="/favicon.svg" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <meta name="description" content="RoceOS" />
    <title>RoceOS</title>
    <link rel="stylesheet" href="/winbox.css" />
    <script src="/winbox.js"></script>
    <script type="module" crossorigin src="/assets/index-Ck2AMJ6h.js"></script>
    <link rel="modulepreload" crossorigin href="/assets/vendor-lIaPRPpR.js">
    <link rel="modulepreload" crossorigin href="/assets/ui-B2U7SRGv.js">
    <link rel="stylesheet" crossorigin href="/assets/index-BTAVuU1g.css">
    <style>
      html, body {{ margin: 0; padding: 0; background: #000 !important; }}
      #video-bg {{ position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; object-fit: cover; z-index: 0; opacity: {opacity}; pointer-events: none; }}
      #root {{ position: relative; z-index: 1; min-height: 100vh; background: transparent !important; }}
      #root > div {{ background: transparent !important; }}
      #root [style*="background-image"] {{ background-image: none !important; }}
      #root [class*="wallpaper"], #root [class*="background"], #root [class*="bg"] {{ background-image: none !important; background-color: transparent !important; }}
      #root .fixed.inset-0.-z-10.overflow-hidden, #root [class*="-z-10"][class*="overflow-hidden"] {{ display: none !important; }}
    </style>
  </head>
  <body>
    <video id="video-bg" src="/{symlink}/{video}" autoplay {muted} loop playsinline></video>
    <div id="root"></div>
  </body>
</html>"""


def load_config():
    config_file = get_config_file()
    if os.path.exists(config_file):
        with open(config_file, "r") as f:
            return json.load(f)
    return {"enabled": False, "video": "", "opacity": 1.0, "muted": True}
def save_config(config):
    config_file = get_config_file()
    os.makedirs(os.path.dirname(config_file), exist_ok=True)
    with open(config_file, "w") as f:
        json.dump(config, f, indent=2)
def is_enabled():
    if not os.path.exists(INDEX_FILE):
        return False
    with open(INDEX_FILE, 'r') as f:
        return 'id="video-bg"' in f.read()


# 注入内容用显式标记包裹，便于可靠地剥离/重注入（OTA 自愈的基础）
# 标记带版本号：CSS/脚本升级后，watchdog 发现旧版本注入会自动剥离重注入，
# 不需要等下一次 OTA 或用户手动 Disable/Enable
INJECT_VERSION = 3
INJECT_START = f"<!-- video-wallpaper:start v{INJECT_VERSION} -->"
INJECT_END = "<!-- video-wallpaper:end -->"
INJECT_STYLE_ID = "video-wallpaper-style"
_INJECT_LOCK = threading.RLock()


def _injection_version(html):
    """返回页面中注入的版本号：None=未注入，1=v1.10.x 无版本标记/旧式注入，2+=带版本标记。"""
    m = re.search(r'<!-- video-wallpaper:start(?:\s+v(\d+))?\s*-->', html)
    if m:
        return int(m.group(1)) if m.group(1) else 1
    return 1 if 'id="video-bg"' in html else None


def _strip_injection(html):
    """从 index.html 内容中剥离壁纸注入，恢复原始页面。
    兼容三种形态：带版本标记（v2+）、无版本标记（v1.10.x）、无标记旧注入（v1.9.x）。"""
    # 1) 标记块（任意版本）+ 带 id 的 style
    html = re.sub(r'[ \t\r\n]*<!-- video-wallpaper:start[^>]*-->.*?' + re.escape(INJECT_END),
                  '', html, flags=re.S)
    html = re.sub(r'<style id="' + INJECT_STYLE_ID + r'">.*?</style>\s*',
                  '', html, flags=re.S)
    # 2) 旧格式（无标记）：video 标签、含 checkWallpaper 的轮询脚本、含 #video-bg 的 style
    html = re.sub(r'[ \t\r\n]*<video id="video-bg"[^>]*>\s*</video>\s*', '', html)
    html = re.sub(r'[ \t\r\n]*<script>(?:(?!</script>)[\s\S])*?checkWallpaper[\s\S]*?</script>',
                  '', html)
    html = re.sub(r'<style>(?:(?!</style>)[\s\S])*?#video-bg\s*\{[\s\S]*?</style>\s*',
                  '', html)
    return html


def get_thumb_dir():
    return os.path.join(get_video_dir(), ".thumbs")

def get_thumb_path(video_name):
    base = os.path.splitext(video_name)[0]
    return os.path.join(get_thumb_dir(), base + ".jpg")

def generate_thumbnail(video_name):
    """用 ffmpeg 提取视频第一帧作为缩略图（同步，供后台线程调用）"""
    video_path = os.path.join(get_video_dir(), video_name)
    thumb_path = get_thumb_path(video_name)
    if os.path.exists(thumb_path):
        return thumb_path
    os.makedirs(get_thumb_dir(), exist_ok=True)
    try:
        # -ss 放在 -i 前面，使用关键帧 seek，速度快很多
        subprocess.run(
            ['ffmpeg', '-y', '-ss', '00:00:01', '-noaccurate_seek',
             '-i', video_path,
             '-vframes', '1', '-q:v', '4', '-vf', 'scale=240:-1',
             thumb_path],
            capture_output=True, timeout=15
        )
        if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
            return thumb_path
    except:
        pass
    return None

# 缩略图生成队列（异步，多线程并发）
thumb_queue = []
thumb_workers = 0
MAX_THUMB_WORKERS = 3
thumb_lock = threading.Lock()

def thumb_worker():
    """后台线程：异步生成缩略图"""
    global thumb_workers
    while True:
        with thumb_lock:
            if not thumb_queue:
                thumb_workers -= 1
                return
            video_name = thumb_queue.pop(0)
        try:
            generate_thumbnail(video_name)
        except:
            pass

def queue_thumbnail(video_name):
    """将视频加入缩略图生成队列"""
    global thumb_workers
    thumb_path = get_thumb_path(video_name)
    if os.path.exists(thumb_path):
        return  # 已有缩略图，跳过
    with thumb_lock:
        if video_name not in thumb_queue:
            thumb_queue.append(video_name)
        # 如果工作线程数不足，启动新的
        if thumb_workers < MAX_THUMB_WORKERS:
            thumb_workers += 1
            t = threading.Thread(target=thumb_worker, daemon=True)
            t.start()

def list_videos():
    """列出视频，不阻塞生成缩略图（只检查是否已存在）"""
    if not os.path.exists(get_video_dir()):
        return []
    videos = []
    for f in os.listdir(get_video_dir()):
        if f.lower().endswith(('.mp4', '.webm', '.ogg')):
            path = os.path.join(get_video_dir(), f)
            thumb_path = get_thumb_path(f)
            if os.path.exists(thumb_path):
                thumb_url = "/api/thumb?video=" + quote(f)
            else:
                thumb_url = None
                queue_thumbnail(f)  # 后台异步生成
            videos.append({"name": f, "size": os.path.getsize(path), "thumb": thumb_url})
    return sorted(videos, key=lambda x: x["name"])



# 转码状态
transcode_state = {
    "running": False,
    "progress": 0,
    "filename": "",
    "error": None,
    "total_duration": 0
}

def ensure_symlink():
    if not os.path.exists(get_video_dir()):
        os.makedirs(get_video_dir(), exist_ok=True)
    assets_dir = os.path.join(WWW_DIR, "assets")
    if not os.path.exists(assets_dir):
        os.makedirs(assets_dir, exist_ok=True)
    target = get_video_dir()
    # 如果符号链接已存在但指向错误路径，删除重建
    if os.path.islink(SYMLINK_PATH):
        if os.readlink(SYMLINK_PATH) != target:
            os.unlink(SYMLINK_PATH)
            os.symlink(target, SYMLINK_PATH)
    elif os.path.exists(SYMLINK_PATH):
        shutil.rmtree(SYMLINK_PATH)
        os.symlink(target, SYMLINK_PATH)
    else:
        os.symlink(target, SYMLINK_PATH)


def enable_wallpaper(video=None, opacity=None, muted=None):
    with _INJECT_LOCK:
        config = load_config()
        if video:
            config["video"] = video
        if opacity is not None:
            config["opacity"] = opacity
        if muted is not None:
            config["muted"] = bool(muted)
        if not config.get("video") or not os.path.exists(os.path.join(get_video_dir(), config["video"])):
            videos = list_videos()
            if videos:
                config["video"] = videos[0]["name"]
            else:
                return False
        if not os.path.exists(INDEX_FILE):
            return False
        config["enabled"] = True
        save_config(config)

        # 取得原始 index.html 内容
        with open(INDEX_FILE, 'r', encoding='utf-8') as f:
            current = f.read()
        if is_enabled():
            # 已注入：优先用备份恢复原始页面
            if os.path.exists(BACKUP_FILE):
                with open(BACKUP_FILE, 'r', encoding='utf-8') as f:
                    original = f.read()
            else:
                # 备份缺失：从当前内容剥离旧注入来恢复原始页面，
                # 绝不能把已注入的内容当原始页面再注入一次（双重注入）
                original = _strip_injection(current)
                with open(BACKUP_FILE, 'w', encoding='utf-8') as f:
                    f.write(original)
        else:
            # 未注入的全新原始页面（含 OTA 更新后的新页面），备份之
            original = current
            shutil.copy2(INDEX_FILE, BACKUP_FILE)

        # Build CSS
        opacity_val = config.get("opacity", 1.0)
        css = f"""<style id="{INJECT_STYLE_ID}">
      html, body {{ margin: 0; padding: 0; background: #000 !important; }}
      #video-bg {{ position: fixed; top: 0; left: 0; width: 100vw; height: 100vh; object-fit: cover; z-index: 0; opacity: {opacity_val}; pointer-events: none; }}
      #root {{ position: relative; z-index: 1; min-height: 100vh; background: transparent !important; }}
      #root > div {{ background: transparent !important; }}
      #root [style*="background-image"] {{ background-image: none !important; }}
      #root [class*="wallpaper"], #root [class*="background"], #root [class*="bg"] {{ background-image: none !important; background-color: transparent !important; }}
      #root .fixed.inset-0.-z-10.overflow-hidden, #root [class*="-z-10"][class*="overflow-hidden"] {{ display: none !important; }}
      /* iNextOS 2026-12 OTA 新增的原生桌面背景层（不透明，会盖住注入的视频）：
         结构为 div.relative.w-full.h-full.overflow-hidden > div.absolute.inset-0，
         内含原生壁纸 video/图片/纯色/渐变。只隐藏带内联 background 样式的那层——
         桌面图标层（Jw）是同结构兄弟节点（内联样式仅 padding-bottom），不能误伤。 */
      #root div.relative.w-full.h-full.overflow-hidden > div.absolute.inset-0[style*="background"] {{ display: none !important; }}
    </style>"""

        # Build video tag + 实时轮询脚本
        muted_attr = "muted" if config.get("muted", True) else ""
        video_tag = f'<video id="video-bg" src="/{SYMLINK_NAME}/{quote(config["video"])}" autoplay {muted_attr} loop playsinline></video>'
        # 实时更新脚本：每1秒轮询，视频变化时自动切换，无需刷新页面
        # 注意：必须用完整地址，因为壁纸页面在路由器主站(80端口)，而API在8686端口
        live_update_script = """<script>
(function() {
  var API_BASE = 'http://' + window.location.hostname + ':8686';
  var curVideo = null; // 记住当前已加载的视频，只有视频切换时才重载，避免 src 编码差异导致每秒重载
  function checkWallpaper() {
    fetch(API_BASE + '/api/status').then(function(r) { return r.json(); }).then(function(data) {
      if (data.enabled && data.video) {
        var video = document.getElementById('video-bg');
        if (curVideo !== data.video) {
          curVideo = data.video;
          var newSrc = '/assets/wallpapers/' + encodeURIComponent(data.video);
          if (video) {
            video.setAttribute('src', newSrc);
            video.load();
            video.play().catch(function(){});
          }
        }
        if (video) {
          if (data.opacity !== undefined) {
            video.style.opacity = data.opacity;
          }
          if (data.muted !== undefined) {
            video.muted = data.muted;
          }
        }
      }
    }).catch(function(){});
  }
  // Run immediately on page load to avoid showing old video first
  checkWallpaper();
  setInterval(checkWallpaper, 1000);
})();
</script>"""

        # Inject CSS before </head>
        html = original.replace('</head>', css + '\n  </head>', 1)
        # Inject video + live update script after <body>（兼容带属性的 <body class=...>）
        m = re.search(r'<body(?:\s[^>]*)?>', html, re.I)
        if not m:
            # 找不到 body 标签：不写坏页面，保留原样
            print("[video-wallpaper] no <body> tag found in index.html, injection skipped", flush=True)
            return False
        block = ('\n    ' + INJECT_START + '\n    ' + video_tag + '\n    '
                 + live_update_script + '\n    ' + INJECT_END)
        html = html[:m.end()] + block + html[m.end():]

        with open(INDEX_FILE, 'w', encoding='utf-8') as f:
            f.write(html)
        return True


def disable_wallpaper():
    with _INJECT_LOCK:
        config = load_config()
        config["enabled"] = False
        save_config(config)
        if os.path.exists(BACKUP_FILE):
            shutil.copy2(BACKUP_FILE, INDEX_FILE)
            return True
        if os.path.exists(INDEX_FILE) and is_enabled():
            # 无备份时直接剥离注入恢复，而不是放任不管
            with open(INDEX_FILE, 'r', encoding='utf-8') as f:
                html = _strip_injection(f.read())
            with open(INDEX_FILE, 'w', encoding='utf-8') as f:
                f.write(html)
            return True
        return False


def delete_video(video_name):
    """Delete a video file. If it's the current video, switch to another or disable."""
    video_name = os.path.basename(video_name) if isinstance(video_name, str) else ''
    if not video_name:
        return False, "No video specified"
    filepath = os.path.join(get_video_dir(), video_name)
    if not os.path.exists(filepath):
        return False, "Video not found"

    config = load_config()
    was_current = (config.get("video") == video_name)

    os.remove(filepath)
    # 同时删除缩略图
    thumb_path = get_thumb_path(video_name)
    if os.path.exists(thumb_path):
        try: os.remove(thumb_path)
        except: pass

    if was_current:
        videos = list_videos()
        if videos and is_enabled():
            config["video"] = videos[0]["name"]
            save_config(config)
            enable_wallpaper()
            return True, "Deleted and switched to: " + videos[0]["name"]
        elif is_enabled():
            disable_wallpaper()
            return True, "Deleted, wallpaper disabled (no videos left)"
        else:
            config["video"] = ""
            save_config(config)
            return True, "Deleted"
    return True, "Deleted: " + video_name


def _cors_allowed_origin(headers):
    """只允许路由器主站（与 API 同主机名的 http/https 默认端口）跨域读取公开端点。
    管理端页面与 API 同源，不需要 CORS；拒绝任意第三方 Origin，避免公开端点被外站脚本读取。
    headers 可能为 None：畸形请求在解析出 headers 前就会走 send_error → end_headers。"""
    if headers is None:
        return None
    origin = headers.get('Origin')
    if not origin:
        return None
    host = headers.get('Host', '')
    hostname = host.split(':')[0].strip().lower()
    if not hostname:
        return None
    if origin in ('http://' + hostname, 'https://' + hostname):
        return origin
    return None


class Handler(BaseHTTPRequestHandler):
    timeout = 30
    def end_headers(self):
        # CORS：仅放行路由器主站来源（壁纸轮询脚本跨端口访问公开端点用）
        # getattr 防护：parse_request 失败时 self.headers 尚不存在（公网扫描器畸形请求）
        origin = _cors_allowed_origin(getattr(self, 'headers', None))
        if origin:
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Vary', 'Origin')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, PUT, OPTIONS')
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        super().end_headers()

    def _client_ip(self):
        """取真实客户端 IP。仅当请求来自本机 nginx 反代（loopback）时才信任 X-Real-IP，
        直连 8686 的客户端伪造该头无效——否则可绕过登录限流或冒充他人 MAC。"""
        if self.client_address[0] in ('127.0.0.1', '::1'):
            rip = (self.headers.get('X-Real-IP') or '').strip()
            if rip:
                return rip
        return self.client_address[0]

    def do_OPTIONS(self):
        # 处理 CORS 预检请求
        self.send_response(200)
        self.end_headers()

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', len(body))
        self.end_headers()
        self.wfile.write(body)

    def send_html(self, html):
        body = html.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', len(body))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        # 公开端点（壁纸判断用，不需要登录）
        if path == '/api/whoami':
            client_ip = self._client_ip()
            mac = self._lookup_mac(client_ip)
            wl = self._read_whitelist()
            self.send_json({"ip": client_ip, "mac": mac, "whitelisted": bool(mac and mac in wl)})
            return
        # 公开端点：主页面壁纸轮询只需要这四个字段。
        # 视频清单/目录路径属于管理信息，移到登录后的 /api/videos，避免泄露给未认证访问者。
        if path == '/api/status':
            config = load_config()
            self.send_json({
                "enabled": is_enabled(),
                "video": config.get("video", ""),
                "opacity": config.get("opacity", 1.0),
                "muted": config.get("muted", True)
            })
            return
        # 登录页和静态资源不需要认证
        if path in ('/login', '/favicon.svg'):
            if path == '/login':
                self.send_html(LOGIN_HTML)
            return
        # 未登录跳转登录页，带 next 参数跳回原页面
        if not _is_authed(self):
            next_url = self.path.split('?')[0]
            self.send_response(302)
            self.send_header('Location', '/login?next=' + next_url)
            self.end_headers()
            return
        if path == '/settings':
            self.send_html(SETTINGS_HTML)
            return
        if path in ('/', '/index.html'):
            self.send_html(FRONTEND)
        elif path == '/api/transcode-status':
            self.send_json({
                "running": transcode_state["running"],
                "progress": transcode_state["progress"],
                "filename": transcode_state["filename"],
                "error": transcode_state["error"]
            })
        elif path == '/api/videos':
            # 管理端专用（需登录）：视频清单 + 当前视频目录
            self.send_json({"videos": list_videos(), "video_dir": get_video_dir()})
        elif path == '/api/thumb':
            from urllib.parse import parse_qs
            parsed = urlparse(self.path)
            params = parse_qs(parsed.query)
            video_name = params.get('video', [''])[0]
            video_name = os.path.basename(video_name)
            if not video_name:
                self.send_json({"error": "no video"}, 400)
                return
            thumb_path = get_thumb_path(video_name)
            if os.path.exists(thumb_path):
                with open(thumb_path, 'rb') as f:
                    data = f.read()
                self.send_response(200)
                self.send_header('Content-Type', 'image/jpeg')
                self.send_header('Content-Length', len(data))
                self.send_header('Cache-Control', 'public, max-age=3600')
                self.end_headers()
                self.wfile.write(data)
            else:
                # 缩略图还没生成，加入队列后台生成，返回 404
                queue_thumbnail(video_name)
                self.send_json({"error": "no thumbnail"}, 404)
        elif path == '/api/whoami':
            # 返回当前客户端 IP 对应的 MAC 和白名单状态
            # 优先用 nginx 反代传来的真实 IP（仅 loopback 来源可信，见 _client_ip）
            client_ip = self._client_ip()
            mac = self._lookup_mac(client_ip)
            wl = self._read_whitelist()
            self.send_json({"ip": client_ip, "mac": mac, "whitelisted": bool(mac and mac in wl)})
        elif path == '/api/whitelist':
            wl = self._read_whitelist()
            self.send_json({"macs": wl})
        elif path == '/admin/whitelist':
            self.send_html(WHITELIST_ADMIN_HTML)
        else:
            self.send_json({"error": "not found"}, 404)


    def _lookup_mac(self, ip):
        # 读 /proc/net/arp 查 MAC（不依赖 ip 命令，host 网络模式下可见宿主机 ARP 表）
        try:
            with open("/proc/net/arp", "r") as f:
                for line in f:
                    parts = line.split()
                    if len(parts) >= 4 and parts[0] == ip:
                        mac = parts[3].lower()
                        if mac != "00:00:00:00:00:00":
                            return mac
        except: pass
        return None

    def _read_whitelist(self):
        wl_file = WHITELIST_FILE
        macs = []
        try:
            with open(wl_file, "r") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and ":" in line:
                        macs.append(line.lower())
        except: pass
        return macs

    def _write_whitelist(self, macs):
        wl_file = WHITELIST_FILE
        lines = ["# 白名单 MAC 列表（每行一个，# 开头为注释）", "# 由视频壁纸管理页面维护"]
        lines.extend(sorted(macs))
        with open(wl_file, "w") as f:
            f.write("\n".join(lines) + "\n")

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            content_length = int(self.headers.get('Content-Length', 0))
        except (TypeError, ValueError):
            content_length = 0
        if content_length > MAX_POST_BODY:
            self.send_json({"error": "payload too large"}, 413)
            self.close_connection = True
            return
        body = self.rfile.read(content_length).decode('utf-8', 'replace') if content_length else '{}'

        if path == '/api/login':
            from urllib.parse import parse_qs
            client_ip = self._client_ip()
            if _login_wait(client_ip):
                self.send_response(302)
                self.send_header('Location', '/login?error=1')
                self.end_headers()
                return
            data = {}
            try: data = json.loads(body)
            except: data = {}
            if not data.get('username'):
                qs = parse_qs(body)
                data = {k: v[0] for k,v in qs.items()}
            if _check_auth(data.get('username',''), data.get('password','')):
                _login_ok(client_ip)
                token = _session_new()
                # 从 form/JSON 里取 next 参数，默认 /；仅接受站内绝对路径
                next_url = data.get('next') or '/'
                if (not isinstance(next_url, str) or not next_url.startswith('/')
                        or next_url.startswith('//') or '\\' in next_url
                        or '\r' in next_url or '\n' in next_url):
                    next_url = '/'
                self.send_response(302)
                self.send_header('Set-Cookie', 'session=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d'
                                 % (token, SESSION_TTL))
                self.send_header('Location', next_url)
                self.end_headers()
            else:
                _login_fail(client_ip)
                self.send_response(302)
                self.send_header('Location', '/login?error=1')
                self.end_headers()
            return
        if path == '/api/change-auth':
            try: data = json.loads(body)
            except: data = {}
            a = _load_auth()
            if not _check_auth(data.get('old_username',''), data.get('old_password','')):
                self.send_json({"ok": False, "error": "当前用户名或密码错误"}, 401); return
            new_user = data.get('new_username') or a['username']
            new_pw = data.get('new_password')
            if new_pw:
                if len(new_pw) < 8:
                    self.send_json({"ok": False, "error": "新密码至少 8 位"}, 400); return
                a = _make_record(new_user, new_pw)
            else:
                a['username'] = new_user
            _save_auth(a)
            _session_drop_others(_get_session(self))
            self.send_json({"ok": True})
            return
        if path == '/api/logout':
            s = _get_session(self)
            _session_drop(s)
            self.send_response(200)
            self.send_header('Set-Cookie', 'session=; Path=/; Max-Age=0')
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
            return
        # whitelist add/remove 需要登录（管理页面）
        if not _is_authed(self):
            self.send_json({"error": "unauthorized"}, 401); return
        if path == '/api/whitelist/add':
            try: data = json.loads(body)
            except: data = {}
            mac = (data.get("mac") or "").strip().lower()
            if not mac or ":" not in mac or len(mac.split(":")) != 6:
                self.send_json({"error": "invalid MAC format"}, 400); return
            wl = self._read_whitelist()
            if mac not in wl:
                wl.append(mac); self._write_whitelist(wl)
            self.send_json({"ok": True, "macs": sorted(wl)})
        elif path == '/api/whitelist/remove':
            try: data = json.loads(body)
            except: data = {}
            mac = (data.get("mac") or "").strip().lower()
            wl = self._read_whitelist()
            if mac in wl:
                wl.remove(mac); self._write_whitelist(wl)
            self.send_json({"ok": True, "macs": sorted(wl)})
        elif path == '/api/enable':
            try:
                data = json.loads(body)
            except:
                data = {}
            video = data.get('video')
            # 与 /api/select 一致：只接受纯文件名，防止 ../ 穿越经 symlink 读到目录外文件
            video = os.path.basename(video) if isinstance(video, str) else None
            opacity = data.get('opacity')
            muted = data.get('muted')
            if opacity is not None:
                try:
                    opacity = float(opacity)
                except:
                    opacity = None
            ensure_symlink()
            if is_enabled():
                # 已启用时只更新配置，靠实时更新脚本自动同步（更快）
                config = load_config()
                if video:
                    config["video"] = video
                if opacity is not None:
                    config["opacity"] = opacity
                if muted is not None:
                    config["muted"] = bool(muted)
                config["enabled"] = True
                save_config(config)
                self.send_json({"success": True, "message": "Updated"})
            else:
                ok = enable_wallpaper(video, opacity, muted)
                if ok:
                    self.send_json({"success": True, "message": "Enabled"})
                else:
                    self.send_json({"success": False, "message": "No video available"}, 400)

        elif path == '/api/disable':
            disable_wallpaper()
            self.send_json({"success": True, "message": "Disabled"})

        elif path == '/api/select':
            try:
                data = json.loads(body)
            except:
                data = {}
            video = data.get('video')
            # 只允许视频目录内的文件名，拒绝路径穿越（与 delete/thumb 的校验一致）
            video = os.path.basename(video) if isinstance(video, str) else ''
            if video and os.path.exists(os.path.join(get_video_dir(), video)):
                config = load_config()
                config["video"] = video
                save_config(config)
                # Always rewrite index.html to show correct video on refresh
                enable_wallpaper()
                self.send_json({"success": True, "message": "Selected: " + video})
            else:
                self.send_json({"success": False, "message": "Not found"}, 400)

        elif path == '/api/delete':
            data = json.loads(body)
            video = data.get('video')
            if video:
                success, msg = delete_video(video)
                self.send_json({"success": success, "message": msg})
            else:
                self.send_json({"success": False, "message": "No video specified"}, 400)

        elif path == '/api/browse':
            try:
                data = json.loads(body)
            except:
                data = {}
            dir_path = data.get('path', '/')
            if not os.path.isabs(dir_path):
                dir_path = '/'
            if not os.path.exists(dir_path):
                self.send_json({"success": False, "message": "Directory not found"}, 404)
                return
            items = []
            parent = os.path.dirname(dir_path.rstrip('/'))
            if parent and parent != dir_path:
                items.append({"name": "..", "path": parent, "type": "dir"})
            try:
                names = os.listdir(dir_path)
            except Exception as e:
                self.send_json({"success": False, "message": str(e)}, 400)
                return
            for name in names:
                try:
                    full_path = os.path.join(dir_path, name)
                    if os.path.isdir(full_path):
                        items.append({"name": name, "path": full_path, "type": "dir"})
                except Exception:
                    pass
            # Sort case-insensitive
            items[1:] = sorted(items[1:], key=lambda x: x["name"].lower())
            self.send_json({"success": True, "current": dir_path, "items": items})
            return

        elif path == '/api/mkdir':
            try:
                data = json.loads(body)
            except:
                data = {}
            parent = data.get('parent', '/')
            name = data.get('name', '').strip()
            if not name:
                self.send_json({"success": False, "message": "Folder name cannot be empty"}, 400)
                return
            if not os.path.isabs(parent):
                parent = '/'
            new_path = os.path.join(parent, name)
            if os.path.exists(new_path):
                self.send_json({"success": False, "message": "Already exists"}, 400)
                return
            try:
                os.makedirs(new_path, exist_ok=True)
                self.send_json({"success": True, "message": "Created: " + new_path, "path": new_path})
            except Exception as e:
                self.send_json({"success": False, "message": str(e)}, 400)
            return


        elif path == '/api/setpath':
            try:
                data = json.loads(body)
            except:
                data = {}
            new_path = data.get('path', '').strip()
            if not new_path:
                self.send_json({"success": False, "message": "Path cannot be empty"}, 400)
                return
            if not os.path.isabs(new_path):
                self.send_json({"success": False, "message": "Must be absolute path"}, 400)
                return
            try:
                os.makedirs(new_path, exist_ok=True)
            except Exception as e:
                self.send_json({"success": False, "message": "Cannot create directory: " + str(e)}, 400)
                return
            test_file = os.path.join(new_path, ".write_test")
            try:
                with open(test_file, 'w') as f:
                    f.write('test')
                os.remove(test_file)
            except Exception as e:
                self.send_json({"success": False, "message": "Directory not writable: " + str(e)}, 400)
                return
            global_config = load_global_config()
            global_config["video_dir"] = new_path
            save_global_config(global_config)
            ensure_symlink()
            if is_enabled():
                enable_wallpaper()
            self.send_json({"success": True, "message": "Path updated to: " + new_path, "video_dir": new_path})

        elif path == '/api/upload':
            # 兼容旧的 base64 方式（小文件）
            try:
                data = json.loads(body)
                filename = data.get('filename', 'video.mp4')
                filedata = data.get('data', '')
                if filename and filedata:
                    filename = os.path.basename(filename)
                    filepath = os.path.join(get_video_dir(), filename)
                    with open(filepath, 'wb') as f:
                        f.write(base64.b64decode(filedata))
                    self.send_json({"success": True, "message": "Uploaded: " + filename, "video": filename})
                else:
                    self.send_json({"success": False, "message": "Upload failed"}, 400)
            except Exception as e:
                self.send_json({"success": False, "message": "Upload failed: " + str(e)}, 400)

        else:
            self.send_json({"error": "not found"}, 404)
    def do_PUT(self):
        global transcode_state
        path = self.path.split('?')[0]
        if path == '/api/upload':
            if not _is_authed(self):
                self.send_json({"error": "unauthorized"}, 401)
                return
            try:
                from urllib.parse import urlparse, parse_qs
                parsed = urlparse(self.path)
                params = parse_qs(parsed.query)
                filename = params.get('filename', ['video.mp4'])[0]
                filename = os.path.basename(filename)
                allowed_ext = ('.mp4', '.webm', '.ogg', '.mkv', '.mov', '.avi',
                              '.flv', '.wmv', '.ts', '.m2ts', '.m4v', '.3gp', '.rmvb')
                if not filename.lower().endswith(allowed_ext):
                    self.send_json({"success": False, "message": "不支持的文件格式"}, 400)
                    return
                if transcode_state["running"]:
                    self.send_json({"success": False, "message": "已有转码任务进行中，请稍候"}, 400)
                    return
                content_length = int(self.headers.get('Content-Length', 0))
                if content_length == 0:
                    self.send_json({"success": False, "message": "空文件"}, 400)
                    return
                if content_length > MAX_UPLOAD_BYTES:
                    self.send_json({"success": False, "message": "文件超过 10GB 上限"}, 413)
                    return
                filepath = os.path.join(get_video_dir(), filename)
                read = 0
                with open(filepath, 'wb') as f:
                    while read < content_length:
                        chunk_size = min(65536, content_length - read)
                        chunk = self.rfile.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        read += len(chunk)
                native_formats = ('.mp4', '.webm', '.ogg')
                if filename.lower().endswith(native_formats):
                    queue_thumbnail(filename)  # 后台异步生成缩略图
                    self.send_json({"success": True, "message": "上传完成: " + filename, "video": filename, "transcode": False})
                else:
                    base = os.path.splitext(filename)[0]
                    dst_path = os.path.join(get_video_dir(), base + '.mp4')
                    t = threading.Thread(target=run_transcode, args=(filepath, dst_path, filename), daemon=True)
                    t.start()
                    self.send_json({"success": True, "message": "上传完成，开始转码...", "video": filename, "transcode": True})
            except Exception as e:
                self.send_json({"success": False, "message": "上传失败: " + str(e)}, 500)
        else:
            self.send_json({"error": "not found"}, 404)

    def log_message(self, format, *args):
        pass


FRONTEND = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Video Wallpaper Manager</title>
<style>
* { margin: 0; padding: 0; box-sizing: border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%); min-height: 100vh; color: #fff; padding: 20px; }
.container { max-width: 800px; margin: 0 auto; }
h1 { text-align: center; margin-bottom: 30px; font-size: 28px; }
.card { background: rgba(255,255,255,0.05); border-radius: 16px; padding: 24px; margin-bottom: 20px; backdrop-filter: blur(10px); border: 1px solid rgba(255,255,255,0.1); }
.status { display: flex; align-items: center; justify-content: space-between; margin-bottom: 20px; }
.status-badge { padding: 6px 16px; border-radius: 20px; font-size: 14px; font-weight: 600; }
.status-on { background: #4CAF50; }
.status-off { background: #666; }
.btn { padding: 12px 24px; border: none; border-radius: 8px; font-size: 16px; cursor: pointer; transition: all 0.3s; font-weight: 600; }
.btn-primary { background: #4CAF50; color: #fff; }
.btn-primary:hover { background: #45a049; }
.btn-danger { background: #f44336; color: #fff; }
.btn-danger:hover { background: #da190b; }
.btn-sm { padding: 6px 12px; font-size: 12px; }
.btn:disabled { opacity: 0.5; cursor: not-allowed; }
.video-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 16px; margin-top: 16px; }
.video-item { background: rgba(255,255,255,0.05); border-radius: 12px; padding: 12px; cursor: pointer; transition: all 0.3s; border: 2px solid transparent; }
.video-item:hover { background: rgba(255,255,255,0.1); transform: translateY(-2px); }
.video-item.active { border-color: #4CAF50; background: rgba(76,175,80,0.1); }
.video-thumb { width: 100%; height: 124px; object-fit: cover; border-radius: 8px; margin-bottom: 10px; background: #222; }
.video-thumb-placeholder { width: 100%; height: 124px; border-radius: 8px; margin-bottom: 10px; background: #222; display: flex; align-items: center; justify-content: center; color: #555; font-size: 12px; }
.video-name { font-size: 13px; margin-bottom: 6px; word-break: break-all; line-height: 1.4; }
.video-size { font-size: 12px; color: #aaa; }
.card-header { display: flex; align-items: center; justify-content: space-between; margin-bottom: 16px; }
.card-header h3 { margin: 0; }
.upload-area { border: 2px dashed rgba(255,255,255,0.3); border-radius: 12px; padding: 40px; text-align: center; cursor: pointer; transition: all 0.3s; }
.upload-area:hover { border-color: #4CAF50; background: rgba(76,175,80,0.05); }
.upload-area.dragover { border-color: #4CAF50; background: rgba(76,175,80,0.1); }
.slider-container { margin: 16px 0; }
.slider-container label { display: block; margin-bottom: 8px; font-size: 14px; color: #aaa; }
input[type="range"] { width: 100%; }
.toast { position: fixed; top: 20px; right: 20px; padding: 16px 24px; border-radius: 8px; color: #fff; font-weight: 600; z-index: 1000; animation: slideIn 0.3s; }
.toast-success { background: #4CAF50; }
.toast-error { background: #f44336; }
@keyframes slideIn { from { transform: translateX(100%); opacity: 0; } to { transform: translateX(0); opacity: 1; } }
.current-video { margin-top: 12px; padding: 12px; background: rgba(0,0,0,0.2); border-radius: 8px; font-size: 14px; }
.modal { position: fixed; top: 0; left: 0; width: 100%; height: 100%; background: rgba(0,0,0,0.7); display: flex; align-items: center; justify-content: center; z-index: 2000; }
.modal-content { background: #1a1a2e; padding: 30px; border-radius: 16px; max-width: 400px; text-align: center; border: 1px solid rgba(255,255,255,0.1); }
.modal-content h3 { margin-bottom: 16px; }
.modal-content p { color: #aaa; margin-bottom: 24px; word-break: break-all; }
.modal-buttons { display: flex; gap: 12px; justify-content: center; }
</style>
</head>
<body>
<div class="container">
  <h1>Video Wallpaper Manager</h1>
  <div class="card">
    <div class="status">
      <span>Status</span>
      <span id="statusBadge" class="status-badge status-off">Disabled</span>
    </div>
    <div id="currentVideo" class="current-video" style="display:none;"></div>
    <div style="display:flex; gap:12px; margin-top:16px;">
      <button id="enableBtn" class="btn btn-primary">Enable</button>
      <button id="disableBtn" class="btn btn-danger" disabled>Disable</button>
    </div>
    <div class="slider-container">
      <label>Opacity: <span id="opacityValue">100%</span></label>
      <input type="range" id="opacitySlider" min="0.1" max="1" step="0.05" value="1">
    </div>
    <div style="display:flex; align-items:center; gap:8px; margin-top:8px;">
      <input type="checkbox" id="mutedCheckbox" checked style="width:18px; height:18px; cursor:pointer;">
      <label for="mutedCheckbox" style="font-size:14px; color:#aaa; cursor:pointer;">Mute (no sound)</label>
    </div>
  </div>
  <div class="card">
    <div class="card-header">
      <h3>Video Directory</h3>
    </div>
    <div style="display:flex; gap:8px; margin-bottom:8px;">
      <input type="text" id="pathInput" style="flex:1; padding:10px; border-radius:8px; border:1px solid rgba(255,255,255,0.2); background:rgba(0,0,0,0.3); color:#fff; font-size:14px;" placeholder="/opt/video-wallpaper/videos">
      <button id="browsePathBtn" class="btn btn-sm" style="background:#2196F3; color:#fff;">Browse</button>
      <button id="savePathBtn" class="btn btn-primary btn-sm">Save</button>
    </div>
    <button id="resetPathBtn" class="btn btn-sm" style="background:#666; color:#fff;">Reset to Default</button>
    <p style="font-size:12px; color:#aaa; margin-top:8px;">Changing path will not delete existing videos. Symlink will be updated automatically.</p>
  </div>
  <div class="card">
    <div class="card-header">
      <h3>Videos</h3>
      <button id="deleteCurrentBtn" class="btn btn-danger btn-sm" disabled>Delete Selected</button>
    </div>
    <div id="videoList" class="video-list"></div>
  </div>
  <div class="card">
    <h3 style="margin-bottom:16px;">Upload</h3>
    <div id="uploadArea" class="upload-area">
      <p>点击或拖拽视频文件到此处上传</p>
      <p style="font-size:12px; color:#aaa; margin-top:8px;">支持 MP4/WebM/OGG 直接播放，MKV/MOV/AVI/FLV 等格式自动转码</p>
    </div>
    <input type="file" id="fileInput" accept="video/*" style="display:none;">
    <div id="transcodeProgress" style="display:none; margin-top:16px;">
      <div style="display:flex; justify-content:space-between; margin-bottom:8px;">
        <span id="transcodeFilename" style="font-size:14px;">转码中...</span>
        <span id="transcodePercent" style="font-size:14px; font-weight:bold;">0%</span>
      </div>
      <div style="width:100%; height:8px; background:#333; border-radius:4px; overflow:hidden;">
        <div id="transcodeBar" style="height:100%; width:0%; background:linear-gradient(90deg,#4CAF50,#8BC34A); transition:width 0.3s;"></div>
      </div>
    </div>
  </div>
</div>
<div id="deleteModal" class="modal" style="display:none;">
  <div class="modal-content">
    <h3>Confirm Delete</h3>
    <p id="deleteModalText">Are you sure?</p>
    <div class="modal-buttons">
      <button id="cancelDelete" class="btn btn-primary">Cancel</button>
      <button id="confirmDelete" class="btn btn-danger">Delete</button>
    </div>
  </div>
</div>
<div id="browseModal" class="modal" style="display:none;">
  <div class="modal-content" style="max-width:500px; text-align:left;">
    <h3 style="margin-bottom:16px;">Select Directory</h3>
    <div id="browseCurrent" style="font-size:13px; color:#aaa; margin-bottom:12px; word-break:break-all;">/</div>
    <div id="browseList" style="max-height:300px; overflow-y:auto; background:rgba(0,0,0,0.2); border-radius:8px; padding:8px; margin-bottom:16px;"></div>
    <div style="display:flex; gap:8px; margin-bottom:12px;">
      <input type="text" id="newFolderInput" style="flex:1; padding:8px; border-radius:6px; border:1px solid rgba(255,255,255,0.2); background:rgba(0,0,0,0.3); color:#fff; font-size:13px;" placeholder="New folder name...">
      <button id="newFolderBtn" class="btn btn-sm" style="background:#FF9800; color:#fff;">New Folder</button>
    </div>
    <div class="modal-buttons">
      <button id="cancelBrowse" class="btn btn-sm" style="background:#666; color:#fff;">Cancel</button>
      <button id="selectBrowse" class="btn btn-primary btn-sm">Select This Dir</button>
    </div>
  </div>
</div>
<script>
async function api(url, options) {
  const res = await fetch(url, options || {});
  return res.json();
}
function showToast(msg, type) {
  const toast = document.createElement('div');
  toast.className = 'toast toast-' + (type || 'success');
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 3000);
}
function formatSize(bytes) {
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1048576) return (bytes/1024).toFixed(1) + ' KB';
  return (bytes/1048576).toFixed(1) + ' MB';
}
// HTML 转义：文件名/目录名来自磁盘，可能包含 <>"' 等字符，
// 拼进 innerHTML/属性前必须转义，否则恶意文件名可注入脚本（存储型 XSS）
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, function(c) {
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
  });
}
let currentSelectedVideo = '';
async function loadStatus() {
  const data = await api('/api/status');
  // 视频清单与目录路径需登录，从管理端专用接口获取
  const lib = await api('/api/videos');
  data.videos = lib.videos || [];
  data.video_dir = lib.video_dir;
  const badge = document.getElementById('statusBadge');
  const enableBtn = document.getElementById('enableBtn');
  const disableBtn = document.getElementById('disableBtn');
  const currentVideo = document.getElementById('currentVideo');
  const opacitySlider = document.getElementById('opacitySlider');
  const opacityValue = document.getElementById('opacityValue');
  if (data.enabled) {
    badge.textContent = 'Enabled';
    badge.className = 'status-badge status-on';
    enableBtn.disabled = true;
    disableBtn.disabled = false;
    currentVideo.style.display = 'block';
    currentVideo.textContent = 'Current: ' + data.video;
  } else {
    badge.textContent = 'Disabled';
    badge.className = 'status-badge status-off';
    enableBtn.disabled = false;
    disableBtn.disabled = true;
    currentVideo.style.display = 'none';
  }
  opacitySlider.value = data.opacity || 1;
  opacityValue.textContent = Math.round((data.opacity || 1) * 100) + '%';
  document.getElementById('mutedCheckbox').checked = data.muted !== false;
  const list = document.getElementById('videoList');
  list.innerHTML = '';
  if (data.videos.length === 0) {
    list.innerHTML = '<p style="color:#aaa; grid-column: 1/-1; text-align:center; padding:20px;">No videos. Upload one below.</p>';
    return;
  }
  data.videos.forEach(v => {
    const item = document.createElement('div');
    item.className = 'video-item' + (v.name === data.video ? ' active' : '');
    const thumbHtml = v.thumb
      ? `<img class="video-thumb" src="${escapeHtml(v.thumb)}" alt="${escapeHtml(v.name)}" loading="lazy" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';">
         <div class="video-thumb-placeholder" style="display:none;">生成中...</div>`
      : '<div class="video-thumb-placeholder">生成中...</div>';
    item.innerHTML = `
      ${thumbHtml}
      <div class="video-name">${escapeHtml(v.name)}</div>
      <div class="video-size">${formatSize(v.size)}</div>
    `;
    item.onclick = () => selectVideo(v.name);
    list.appendChild(item);
  });
  // Enable/disable delete button
  currentSelectedVideo = data.video || '';
  const deleteBtn = document.getElementById('deleteCurrentBtn');
  deleteBtn.disabled = !data.video || data.videos.length === 0;
  if (data.video_dir) {
    document.getElementById('pathInput').value = data.video_dir;
  }
  // 如果还有视频没有缩略图，5秒后自动刷新（后台生成中）
  const missingThumbs = data.videos.filter(v => !v.thumb).length;
  if (missingThumbs > 0) {
    setTimeout(loadStatus, 5000);
  }
}

document.getElementById('savePathBtn').onclick = async function() {
  const path = document.getElementById('pathInput').value.trim();
  if (!path) { showToast('Path cannot be empty', 'error'); return; }
  const res = await api('/api/setpath', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({path: path})});
  showToast(res.message, res.success ? 'success' : 'error');
  if (res.success) loadStatus();
};
document.getElementById('resetPathBtn').onclick = async function() {
  document.getElementById('pathInput').value = '/opt/video-wallpaper/videos';
  const res = await api('/api/setpath', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({path: '/opt/video-wallpaper/videos'})});
  showToast(res.message, res.success ? 'success' : 'error');
  if (res.success) loadStatus();
};
function showDeleteModal() {
  if (!currentSelectedVideo) return;
  document.getElementById('deleteModalText').textContent = 'Delete "' + currentSelectedVideo + '"? This cannot be undone.';
  document.getElementById('deleteModal').style.display = 'flex';
}
document.getElementById('deleteCurrentBtn').onclick = showDeleteModal;
document.getElementById('cancelDelete').onclick = () => {
  document.getElementById('deleteModal').style.display = 'none';
};
document.getElementById('confirmDelete').onclick = async () => {
  if (!currentSelectedVideo) return;
  const res = await api('/api/delete', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({video: currentSelectedVideo})
  });
  showToast(res.message, res.success ? 'success' : 'error');
  document.getElementById('deleteModal').style.display = 'none';
  loadStatus();
};
document.getElementById('enableBtn').onclick = async () => {
  const opacity = parseFloat(document.getElementById('opacitySlider').value);
  const muted = document.getElementById('mutedCheckbox').checked;
  const res = await api('/api/enable', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({opacity, muted})});
  showToast(res.message, res.success ? 'success' : 'error');
  loadStatus();
};
document.getElementById('mutedCheckbox').onchange = async () => {
  const badge = document.getElementById('statusBadge');
  if (badge.textContent === 'Enabled') {
    const opacity = parseFloat(document.getElementById('opacitySlider').value);
    const muted = document.getElementById('mutedCheckbox').checked;
    await api('/api/enable', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({opacity, muted})});
    showToast(muted ? 'Muted' : 'Sound on');
  }
};
document.getElementById('disableBtn').onclick = async () => {
  const res = await api('/api/disable', {method:'POST'});
  showToast(res.message);
  loadStatus();
};
document.getElementById('opacitySlider').oninput = (e) => {
  document.getElementById('opacityValue').textContent = Math.round(e.target.value * 100) + '%';
};
async function selectVideo(name) {
  const res = await api('/api/select', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({video: name})});
  showToast(res.message);
  loadStatus();
}
const uploadArea = document.getElementById('uploadArea');
const fileInput = document.getElementById('fileInput');
uploadArea.onclick = () => fileInput.click();
uploadArea.ondragover = (e) => { e.preventDefault(); uploadArea.classList.add('dragover'); };
uploadArea.ondragleave = () => uploadArea.classList.remove('dragover');
uploadArea.ondrop = (e) => {
  e.preventDefault();
  uploadArea.classList.remove('dragover');
  if (e.dataTransfer.files.length) uploadFile(e.dataTransfer.files[0]);
};
fileInput.onchange = (e) => { if (e.target.files.length) uploadFile(e.target.files[0]); };
let transcodePollTimer = null;
async function uploadFile(file) {
  if (file.size > 10 * 1024 * 1024 * 1024) {
    showToast('文件太大，最大支持 10GB', 'error');
    return;
  }
  showToast('上传中...');
  try {
    const res = await fetch('/api/upload?filename=' + encodeURIComponent(file.name), {
      method: 'PUT',
      body: file
    });
    const data = await res.json();
    if (!data.success) {
      showToast(data.message, 'error');
      return;
    }
    if (data.transcode) {
      // 显示进度条，开始轮询
      document.getElementById('transcodeProgress').style.display = 'block';
      document.getElementById('transcodeFilename').textContent = '转码中: ' + data.video;
      document.getElementById('transcodePercent').textContent = '0%';
      document.getElementById('transcodeBar').style.width = '0%';
      showToast('上传完成，开始转码...', 'success');
      pollTranscode();
    } else {
      showToast(data.message, 'success');
      loadStatus();
    }
  } catch(e) {
    showToast('上传失败: ' + e.message, 'error');
  }
}
function pollTranscode() {
  if (transcodePollTimer) clearInterval(transcodePollTimer);
  transcodePollTimer = setInterval(async () => {
    try {
      const res = await fetch('/api/transcode-status');
      const data = await res.json();
      document.getElementById('transcodePercent').textContent = data.progress + '%';
      document.getElementById('transcodeBar').style.width = data.progress + '%';
      if (data.error) {
        clearInterval(transcodePollTimer);
        transcodePollTimer = null;
        showToast('转码失败: ' + data.error + '，原文件已删除', 'error');
        document.getElementById('transcodeProgress').style.display = 'none';
        loadStatus();
      } else if (!data.running && data.progress >= 100) {
        clearInterval(transcodePollTimer);
        transcodePollTimer = null;
        showToast('转码完成', 'success');
        document.getElementById('transcodeProgress').style.display = 'none';
        loadStatus();
      }
    } catch(e) {}
  }, 500);
}
// Directory browser
let browseCurrentPath = '/';
async function browseDir(path) {
  const res = await api('/api/browse', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({path: path})});
  if (!res.success) { showToast(res.message, 'error'); return; }
  browseCurrentPath = res.current;
  document.getElementById('browseCurrent').textContent = res.current;
  const list = document.getElementById('browseList');
  list.innerHTML = '';
  res.items.forEach(function(item) {
    const div = document.createElement('div');
    div.style.cssText = 'padding:8px 12px; cursor:pointer; border-radius:6px; display:flex; align-items:center; gap:8px;';
    div.onmouseover = function() { div.style.background = 'rgba(255,255,255,0.1)'; };
    div.onmouseout = function() { div.style.background = 'transparent'; };
    const icon = item.name === '..' ? '..' : '[DIR]';
    div.innerHTML = '<span style="font-size:14px; color:#4CAF50; min-width:50px;">' + icon + '</span><span style="font-size:14px;">' + escapeHtml(item.name) + '</span>';
    div.onclick = function() { browseDir(item.path); };
    list.appendChild(div);
  });
}
document.getElementById('browsePathBtn').onclick = function() {
  const current = document.getElementById('pathInput').value || '/';
  browseDir(current);
  document.getElementById('browseModal').style.display = 'flex';
};
document.getElementById('cancelBrowse').onclick = function() {
  document.getElementById('browseModal').style.display = 'none';
};
document.getElementById('selectBrowse').onclick = function() {
  document.getElementById('pathInput').value = browseCurrentPath;
  document.getElementById('browseModal').style.display = 'none';
  showToast('Path selected: ' + browseCurrentPath);
};
document.getElementById('newFolderBtn').onclick = async function() {
  const name = document.getElementById('newFolderInput').value.trim();
  if (!name) { showToast('Enter folder name', 'error'); return; }
  const res = await api('/api/mkdir', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({parent: browseCurrentPath, name: name})});
  showToast(res.message, res.success ? 'success' : 'error');
  if (res.success) {
    document.getElementById('newFolderInput').value = '';
    browseDir(browseCurrentPath);
  }
};
document.getElementById('newFolderInput').addEventListener('keypress', function(e) {
  if (e.key === 'Enter') document.getElementById('newFolderBtn').click();
});
loadStatus();
</script>

<footer style="margin-top: 40px; padding: 20px; text-align: center; color: #888; font-size: 13px; border-top: 1px solid #333;">
  <p style="margin: 5px 0;">作者 / Author: 豆包、ReAsuna</p>
  <p style="margin: 5px 0;">邮箱 / Email: <a href="mailto:reasuna@reasuna.com" style="color: #6699ff;">reasuna@reasuna.com</a></p>
  <p style="margin: 5px 0;">项目 / Project: <a href="https://github.com/reasuna0/video-wallpaper-inextos" target="_blank" style="color: #6699ff;">https://github.com/reasuna0/video-wallpaper-inextos</a></p>
</footer>

</body>
</html>"""






def get_video_duration(filepath):
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
             '-of', 'default=noprint_wrappers=1:nokey=1', filepath],
            capture_output=True, text=True, timeout=30
        )
        return float(result.stdout.strip())
    except:
        return 0

def run_transcode(src_path, dst_path, filename):
    global transcode_state
    try:
        transcode_state["running"] = True
        transcode_state["progress"] = 0
        transcode_state["filename"] = filename
        transcode_state["error"] = None
        total = get_video_duration(src_path)
        transcode_state["total_duration"] = total
        cmd = [
            'ffmpeg', '-y', '-i', src_path,
            '-c:v', 'libx264', '-preset', 'fast', '-crf', '23',
            '-c:a', 'aac', '-b:a', '128k',
            '-movflags', '+faststart',
            dst_path
        ]
        proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
        for line in proc.stderr:
            match = re.search(r'time=(\d+):(\d+):(\d+\.\d+)', line)
            if match and total > 0:
                h, m, s = int(match.group(1)), int(match.group(2)), float(match.group(3))
                current = h * 3600 + m * 60 + s
                transcode_state["progress"] = min(99, int(current / total * 100))
        proc.wait()
        if proc.returncode == 0 and os.path.exists(dst_path):
            os.remove(src_path)
            transcode_state["progress"] = 100
            transcode_state["running"] = False
            # 转码完成后生成缩略图
            base = os.path.splitext(filename)[0]
            queue_thumbnail(base + '.mp4')
            time.sleep(2)
            transcode_state["filename"] = ""
        else:
            raise Exception(f"ffmpeg exit code {proc.returncode}")
    except Exception as e:
        transcode_state["running"] = False
        transcode_state["error"] = str(e)
        if os.path.exists(src_path):
            try: os.remove(src_path)
            except: pass
        if os.path.exists(dst_path):
            try: os.remove(dst_path)
            except: pass
        time.sleep(5)
        transcode_state["filename"] = ""
        transcode_state["error"] = None

def register_app_icon():
    """Register app icon in iNextOS dashboard"""
    db_path = ROCEOS_DB
    if not os.path.exists(db_path):
        return
    try:
        db = sqlite3.connect(db_path)
        cursor = db.cursor()
        cursor.execute("SELECT id FROM installed_apps WHERE app_id='video-wallpaper'")
        if cursor.fetchone():
            cursor.execute("""
                UPDATE installed_apps SET status='running', version=?, updated_at=datetime('now')
                WHERE app_id='video-wallpaper'
            """, (VERSION,))
        else:
            cursor.execute("""
                INSERT INTO installed_apps
                (user_id, app_id, app_type, name, icon_url, version, status, config,
                 window_type, webapp_port, webapp_url, created_at, updated_at)
                VALUES (1, 'video-wallpaper', 'system', 'Video Wallpaper',
                        'https://cdn.jsdelivr.net/gh/walkxcode/dashboard-icons/png/jellyfin.png',
                        ?, 'running', '{}', 'newWindow', ?, '/',
                        datetime('now'), datetime('now'))
            """, (VERSION, PORT))
        db.commit()
        db.close()
    except Exception as e:
        print("Failed to register app icon:", e, flush=True)


WATCHDOG_INTERVAL = int(os.environ.get("VW_WATCHDOG_INTERVAL", "10"))


def watchdog_once():
    """单轮自愈检查（供测试直接调用）。返回本轮是否执行了修复。
    场景1：iNextOS OTA 更新覆盖了 index.html / 删掉了 assets/wallpapers 符号链接，
           配置里 enabled=True 但注入已丢失 → 自动重新注入。
    场景2：注入还在但版本过旧（如 CSS 未适配新 OTA 的原生背景层）→ 自动升级重注入。"""
    repaired = False
    try:
        ensure_symlink()
        config = load_config()
        if config.get("enabled") and os.path.exists(INDEX_FILE):
            with open(INDEX_FILE, 'r', encoding='utf-8') as f:
                html = f.read()
            ver = _injection_version(html)
            if ver is None:
                print("[video-wallpaper] injection missing (system update?), re-injecting", flush=True)
                if enable_wallpaper():
                    repaired = True
            elif ver < INJECT_VERSION:
                print(f"[video-wallpaper] injection outdated (v{ver} < v{INJECT_VERSION}), upgrading", flush=True)
                if enable_wallpaper():
                    repaired = True
    except Exception as e:
        print("[video-wallpaper] watchdog error:", e, flush=True)
    return repaired


def watchdog_loop():
    while True:
        time.sleep(WATCHDOG_INTERVAL)
        watchdog_once()


def main():
    ensure_symlink()
    register_app_icon()
    watchdog_once()  # 启动即自检：上次停机期间若发生 OTA，立刻恢复壁纸
    threading.Thread(target=watchdog_loop, daemon=True).start()
    server = ThreadingHTTPServer(('0.0.0.0', PORT), Handler)
    print("Video Wallpaper Manager v" + VERSION + " started on port " + str(PORT), flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()





