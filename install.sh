#!/bin/bash
set -e
APP_DIR="/opt/video-wallpaper"
COMPOSE_DIR="/opt/roceos/apps/video-wallpaper"
PORT=8686
VERSION="1.10.2"

echo "=== Video Wallpaper v${VERSION} Installer ==="

# 创建目录
mkdir -p "$APP_DIR/videos"
mkdir -p "$COMPOSE_DIR"

# 复制文件
cp server.py "$APP_DIR/server.py"
chmod +x "$APP_DIR/server.py"
cp docker-compose.yml "$COMPOSE_DIR/docker-compose.yml"
cp Dockerfile "$COMPOSE_DIR/Dockerfile"

# 初始化配置
if [ ! -f "$APP_DIR/config.json" ]; then
    echo '{"video_dir": "/opt/video-wallpaper/videos"}' > "$APP_DIR/config.json"
fi

# 管理密码：新装让你设一个，已装则显示账号并问要不要重设
VW_USER="${VW_ADMIN_USER:-admin}"

# 现有 auth.json 里的用户名（读不到就输出空）
current_admin_user() {
    AUTH_PATH="$APP_DIR/auth.json" python3 - <<'PYEOF' 2>/dev/null
import json, os
try:
    with open(os.environ["AUTH_PATH"]) as f:
        print(json.load(f).get("username", "") or "")
except Exception:
    print("")
PYEOF
}

# 写 auth.json：加盐 PBKDF2，迭代次数从 server.py 现读，避免两处常数不一致
write_auth() {  # $1 用户名，$2 密码
    ROUNDS=$(sed -n 's/^PBKDF2_ROUNDS[[:space:]]*=[[:space:]]*\([0-9]\{1,\}\).*/\1/p' "$APP_DIR/server.py" | head -1)
    [ -n "$ROUNDS" ] || ROUNDS=260000
    VW_USER="$1" VW_PW="$2" VW_ROUNDS="$ROUNDS" AUTH_PATH="$APP_DIR/auth.json" python3 -c '
import hashlib, json, os, secrets
user, pw = os.environ["VW_USER"], os.environ["VW_PW"]
rounds = int(os.environ["VW_ROUNDS"])
salt = secrets.token_hex(16)
rec = {"username": user, "salt": salt,
       "password_hash": hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), rounds).hex(),
       "algo": "pbkdf2_sha256_%d" % rounds}
fd = os.open(os.environ["AUTH_PATH"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(rec, f)
'
    chmod 600 "$APP_DIR/auth.json"
}

# 交互读新密码：≥8 位、两次一致；直接回车表示"不设，随机生成"。成功后密码在 VW_NEWPW
ask_new_password() {
    VW_NEWPW=""
    while :; do
        P1=""
        read -r -s -p "  新密码（至少 8 位，直接回车则自动随机生成）: " P1 || { echo; return 1; }
        echo
        if [ -z "$P1" ]; then VW_NEWPW=""; return 0; fi
        if [ "${#P1}" -lt 8 ]; then echo "  至少 8 位，请重输"; continue; fi
        P2=""
        read -r -s -p "  再输一次确认: " P2 || { echo; return 1; }
        echo
        if [ "$P1" = "$P2" ]; then VW_NEWPW="$P1"; return 0; fi
        echo "  两次不一致，请重输"
    done
}

if [ ! -f "$APP_DIR/auth.json" ]; then
    if [ -t 0 ]; then
        echo "首次安装：设置视频壁纸后台的登录账号和密码"
        # 没有用 VW_ADMIN_USER 指定时，问一次用户名（默认 admin）
        if [ -z "${VW_ADMIN_USER:-}" ]; then
            while :; do
                U=""
                read -r -p "  登录用户名（直接回车用 admin）: " U || { echo; break; }
                U="${U:-admin}"
                case "$U" in
                    *[!A-Za-z0-9_.-]*) echo "  只能用字母、数字和 _ . -，请重输"; continue ;;
                esac
                if [ "${#U}" -lt 1 ] || [ "${#U}" -gt 20 ]; then echo "  长度 1-20 位，请重输"; continue; fi
                VW_USER="$U"
                break
            done
        fi
        echo "  登录账号：$VW_USER（插件自己的账号，与 iNextOS 的账号无关）"
        if ask_new_password; then
            if [ -n "$VW_NEWPW" ]; then
                write_auth "$VW_USER" "$VW_NEWPW"
                echo "  已设置；口令只保存加盐哈希（$APP_DIR/auth.json，权限 600）"
            else
                echo "  未设置，将随机生成；安装完成后用下面这条查看："
                echo "    docker logs video-wallpaper 2>&1 | grep -i \"admin credentials\""
            fi
            unset VW_NEWPW
        fi
    fi
else
    CUR_USER=$(current_admin_user)
    [ -n "$CUR_USER" ] || CUR_USER="$VW_USER"
    echo "已检测到已有的后台登录密码，本次不改动"
    echo "  登录账号：$CUR_USER"
    echo "  密码：上次安装时设的那个（脚本只存哈希，回显不了）"
    if [ -t 0 ]; then
        VW_YN=""
        read -r -p "  要重设密码吗？[y/N]: " VW_YN || VW_YN=""
        case "$VW_YN" in
            y|Y|yes|YES)
                if ask_new_password; then
                    if [ -n "$VW_NEWPW" ]; then
                        write_auth "$CUR_USER" "$VW_NEWPW"
                        echo "  已重设（账号仍是 $CUR_USER）"
                    else
                        echo "  没输入新密码，保持原密码不变"
                    fi
                    unset VW_NEWPW
                fi
                ;;
            *)
                echo "  保持原密码不变（确实忘了：rm -f $APP_DIR/auth.json 后重跑本脚本）"
                ;;
        esac
        unset VW_YN
    fi
fi

# 停止旧容器（stdout 也丢掉，否则会多打印一行容器名）
docker stop video-wallpaper >/dev/null 2>&1 || true
docker rm video-wallpaper >/dev/null 2>&1 || true

# 构建预装 ffmpeg 的镜像
echo "Building ffmpeg image (first time may take 1-2 min)..."
docker build -t video-wallpaper:ffmpeg -f "$COMPOSE_DIR/Dockerfile" "$COMPOSE_DIR" 2>&1 | tail -3

# 启动容器
cd "$COMPOSE_DIR"
docker compose up -d 2>&1
sleep 5

# 注册应用到数据库
python3 << 'PYEOF'
import sqlite3, os, json

VERSION = "1.10.2"
db_path = "/opt/roceos/data/roceos.db"
if os.path.exists(db_path):
    try:
        db = sqlite3.connect(db_path)
        cursor = db.cursor()

        # 读取 compose 文件内容
        with open("/opt/roceos/apps/video-wallpaper/docker-compose.yml") as f:
            compose_content = f.read()

        cursor.execute("SELECT id FROM installed_apps WHERE app_id='video-wallpaper'")
        if cursor.fetchone():
            cursor.execute("""
                UPDATE installed_apps
                SET status='running', version=?, compose_file=?,
                    icon_url='/api/v1/icons/vito-deploy.svg',
                    install_path='/opt/roceos/apps/video-wallpaper',
                    window_type='webapp', webapp_url='/apps/video-wallpaper/',
                    updated_at=datetime('now')
                WHERE app_id='video-wallpaper'
            """, (VERSION, compose_content))
        else:
            cursor.execute("""
                INSERT INTO installed_apps
                (user_id, app_id, app_type, name, icon_url, version, status, config,
                 compose_file, install_path, window_type, webapp_port, webapp_url,
                 created_at, updated_at)
                VALUES (1, 'video-wallpaper', 'docker', 'Video Wallpaper',
                        '/api/v1/icons/vito-deploy.svg', ?, 'running', ?,
                        ?, '/opt/roceos/apps/video-wallpaper',
                        'webapp', 8686, '/apps/video-wallpaper/',
                        datetime('now'), datetime('now'))
            """, (VERSION, '{"HTTP_PORT":8686,"VERSION":"%s"}' % VERSION, compose_content))
        db.commit()
        db.close()
        print("App registered in database")
    except Exception as e:
        print("Warning:", e)
PYEOF

# 应用商店同步：默认执行（问一次 iNextOS 登录账号和密码）；--no-sync 跳过
DO_SYNC=1
for arg in "$@"; do
    case "$arg" in
        --no-sync|--skip-sync) DO_SYNC=0 ;;
        --sync) DO_SYNC=1 ;;
    esac
done

# 应用商店同步用的 iNextOS 账号：问你要，不去翻数据库

ROCEOS_ACCOUNT=""

# 调 iNextOS 登录接口。输出：TOKEN <token> / NEEDCAPTCHA / NOAUTH / 2FA / ERR
# 注意：后台只在“登录失败”时才回 captcha_required，成功登录不要求验证码
roceos_login() {  # $1 密码  $2 captcha_id（可选）  $3 验证码（可选）
    ROCEOS_USER="$ROCEOS_ACCOUNT" ROCEOS_PASS="$1" ROCEOS_CID="${2:-}" ROCEOS_CANS="${3:-}" python3 -c '
import json, os, urllib.request, urllib.error
payload = {"username": os.environ["ROCEOS_USER"], "password": os.environ["ROCEOS_PASS"]}
cid = os.environ.get("ROCEOS_CID") or ""
if cid:
    payload["captcha_id"] = cid
    payload["captcha_answer"] = os.environ.get("ROCEOS_CANS") or ""
req = urllib.request.Request("http://127.0.0.1:8080/api/v1/auth/login",
                             data=json.dumps(payload).encode(),
                             headers={"Content-Type": "application/json"})
try:
    with urllib.request.urlopen(req, timeout=10) as r:
        obj = json.load(r)
except urllib.error.HTTPError as e:
    try:
        obj = json.loads(e.read().decode("utf-8", "replace"))
    except Exception:
        obj = {}
except Exception:
    print("ERR")
    raise SystemExit
data = obj.get("data") or {}
if obj.get("code") == 200 and data.get("accessToken"):
    print("TOKEN " + data["accessToken"])
elif data.get("requiresTwoFactor") or data.get("twoFactorToken"):
    print("2FA")
else:
    print("NEEDCAPTCHA" if obj.get("captcha_required") else "NOAUTH")
' 2>/dev/null
}

# 取一张验证码图，存到 $1，输出 captcha_id
roceos_captcha() {
    ROCEOS_IMG="$1" python3 -c '
import base64, json, os, urllib.request
try:
    with urllib.request.urlopen("http://127.0.0.1:8080/api/v1/auth/captcha", timeout=10) as r:
        obj = json.load(r)
except Exception:
    print("")
    raise SystemExit
d = obj.get("data") or {}
img = d.get("captcha_image") or ""
if img.startswith("data:") and "," in img:
    img = img.split(",", 1)[1]
try:
    if img:
        with open(os.environ["ROCEOS_IMG"], "wb") as f:
            f.write(base64.b64decode(img))
except Exception:
    pass
print(d.get("captcha_id") or "")
' 2>/dev/null
}

TOKEN=""

if [ -n "${ROCEOS_TOKEN:-}" ]; then
    TOKEN="$ROCEOS_TOKEN"
    echo "使用 ROCEOS_TOKEN 同步应用商店"
elif [ "$DO_SYNC" = "1" ]; then
    echo ""
    echo "同步到 iNextOS 应用商店：需要 iNextOS（软路由）后台的登录账号和密码"
    echo "  只用于这一次同步，不会改动任何密码；不想同步可加 --no-sync"

    if [ -n "${ROCEOS_ADMIN_USER:-}" ]; then
        ROCEOS_ACCOUNT="$ROCEOS_ADMIN_USER"
        echo "  iNextOS 登录账号：${ROCEOS_ACCOUNT}（来自 ROCEOS_ADMIN_USER）"
    elif [ -t 0 ]; then
        read -r -p "  iNextOS（软路由）登录账号: " ROCEOS_ACCOUNT || ROCEOS_ACCOUNT=""
    fi

    if [ -z "$ROCEOS_ACCOUNT" ]; then
        echo "  未提供 iNextOS 登录账号，跳过应用商店同步（可 ROCEOS_ADMIN_USER=账号 重跑）"
    elif [ -n "${ROCEOS_ADMIN_PASS:-}" ]; then
        RES=$(roceos_login "$ROCEOS_ADMIN_PASS")
        unset ROCEOS_ADMIN_PASS
        case "$RES" in
            "TOKEN "*)   TOKEN="${RES#TOKEN }" ;;
            ERR)         echo "  无法访问后台登录接口（127.0.0.1:8080），跳过同步" ;;
            2FA)         echo "  该账号启用了两步验证，脚本无法自动登录，跳过同步" ;;
            *)           echo "  iNextOS 账号或密码不正确，这次先不同步（插件本身已装好）" ;;
        esac
    elif [ -t 0 ]; then
        VW_TRY=0
        P=""
        CAP_FILE="$PWD/captcha.png"
        while [ "$VW_TRY" -lt 3 ]; do
            CAP_ID=""
            CAP_ANS=""
            if [ -z "$P" ]; then
                read -r -s -p "  请输入 iNextOS（软路由）登录账号 ${ROCEOS_ACCOUNT} 的密码（仅本次同步使用，不改动它）: " P || true
                echo
                [ -z "$P" ] && break
            else
                CAP_ID=$(roceos_captcha "$CAP_FILE")
                if [ -z "$CAP_ID" ]; then
                    echo "  取验证码失败，跳过应用商店同步"
                    break
                fi
                echo "  后台要求验证码（因为刚才登录失败）。图已存到：$CAP_FILE"
                echo "    在 Windows 里打开安装目录下的 captcha.png，把图上的字符输进来"
                read -r -p "  验证码: " CAP_ANS || CAP_ANS=""
                [ -z "$CAP_ANS" ] && break
            fi
            RES=$(roceos_login "$P" "$CAP_ID" "$CAP_ANS")
            case "$RES" in
                "TOKEN "*) TOKEN="${RES#TOKEN }"; break ;;
                ERR)       echo "  无法访问后台登录接口（127.0.0.1:8080），跳过同步"; break ;;
                2FA)       echo "  该账号启用了两步验证，脚本无法自动登录，跳过同步"; break ;;
                NEEDCAPTCHA)
                    VW_TRY=$((VW_TRY + 1))
                    echo "  账号或密码不正确（${VW_TRY}/3）"
                    ;;
                *)
                    VW_TRY=$((VW_TRY + 1))
                    echo "  账号或密码不正确（${VW_TRY}/3）"
                    P=""
                    ;;
            esac
        done
        rm -f "$CAP_FILE"
        unset P CAP_ANS
        if [ -z "$TOKEN" ] && [ "$VW_TRY" -ge 3 ]; then
            echo "  连续 3 次没登上，这次先不同步应用商店（插件已经装好，不影响使用）"
            echo "  想补同步：确认账号密码后重跑 bash install.sh --sync，或 ROCEOS_TOKEN=… bash install.sh"
        fi
    fi
fi

if [ -n "$TOKEN" ]; then
    # 失败也不能让 set -e 把整个安装中断
    if curl -fsS -X POST http://127.0.0.1:8080/api/v1/appstore/sync-from-docker \
         -H "Authorization: Bearer $TOKEN" >/dev/null 2>&1; then
        echo "已同步到 iNextOS 应用商店"
    else
        echo "应用商店同步请求失败（token 可能已过期或后台接口返回异常），插件本身已装好"
    fi
else
    if [ "$DO_SYNC" = "1" ]; then
        echo "本次没有同步应用商店（原因见上面的提示）；插件已装好，可用 --sync 单独补"
    else
        echo "已按 --no-sync 跳过应用商店同步；应用条目已直接写入 roceos.db"
    fi
fi

# 应用商店同步接口会用默认图标覆盖记录，这里在同步之后再校正一次图标
python3 << 'PYEOF' 2>/dev/null || true
import sqlite3
try:
    db = sqlite3.connect("/opt/roceos/data/roceos.db")
    db.execute("UPDATE installed_apps SET icon_url=? WHERE app_id='video-wallpaper'",
               ("/api/v1/icons/vito-deploy.svg",))
    db.commit()
    db.close()
except Exception:
    pass
PYEOF

# 自动创建桌面快捷方式（找空位）
python3 << 'PYEOF'
import sqlite3, json, time

db = sqlite3.connect("/opt/roceos/data/roceos.db")
cursor = db.cursor()
cursor.execute("SELECT icon_positions FROM desktop_layouts WHERE user_id=1")
positions = json.loads(cursor.fetchone()[0])

# 移除旧的
positions = [p for p in positions if p.get('label') != 'Video Wallpaper']

# 找空位
occupied = set((p['x'], p['y']) for p in positions)
found = None
for col in range(20):
    x = 16 + col * 100
    for row in range(5):
        y = 16 + row * 110
        if (x, y) not in occupied:
            found = (x, y)
            break
    if found:
        break
if not found:
    found = (16, 676)

x, y = found
shortcut = {
    "id": f"shortcut-{int(time.time()*1000)}",
    "x": x, "y": y,
    "label": "Video Wallpaper",
    "iconType": "custom",
    "windowTitle": "Video Wallpaper",
    "customIcon": "/api/v1/icons/vito-deploy.svg",
    "shortcutUrl": "http://192.168.100.1/apps/video-wallpaper/",
    "openMode": "iframe"
}
positions.append(shortcut)
cursor.execute("UPDATE desktop_layouts SET icon_positions=? WHERE user_id=1",
               (json.dumps(positions),))
db.commit()
db.close()
print(f"Desktop shortcut created at ({x}, {y})")
PYEOF

echo ""
echo "=== Installation Complete ==="
echo "Access: http://192.168.100.1/apps/video-wallpaper/"
echo "       （直连端口: http://192.168.100.1:$PORT）"
echo "Default video dir: /opt/video-wallpaper/videos"
echo "Desktop shortcut: auto-created"
echo "See README.md for full documentation"
