# -*- coding: utf-8 -*-
"""v1.9.1 安全修复回归测试（S1/S2/S4/S5）。
全部在临时目录中运行，不触碰生产路径。运行: python tests/test_security.py
"""
import io
import json
import os
import sys
import tempfile
import types
import unittest

_TMP = tempfile.mkdtemp(prefix="vw-test-")
os.environ["VW_APP_DIR"] = os.path.join(_TMP, "app")
os.environ["VW_WWW_DIR"] = os.path.join(_TMP, "www")
os.environ["VW_WHITELIST_FILE"] = os.path.join(_TMP, "whitelist-macs.txt")
os.environ["VW_ROCEOS_DB"] = os.path.join(_TMP, "nonexistent.db")
os.environ["VW_PORT"] = "18686"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

APP = os.environ["VW_APP_DIR"]
WWW = os.environ["VW_WWW_DIR"]
VIDEOS = os.path.join(APP, "videos")
os.makedirs(VIDEOS, exist_ok=True)
os.makedirs(WWW, exist_ok=True)
with open(os.path.join(VIDEOS, "clip.mp4"), "wb") as f:
    f.write(b"\x00" * 16)
with open(os.path.join(APP, "secret.mp4"), "wb") as f:
    f.write(b"secret")
with open(server.INDEX_FILE, "w", encoding="utf-8") as f:
    f.write("<html><head></head><body><div id='root'></div></body></html>")

PASSWORD = "test-password-123"
server._save_auth(server._make_record("admin", PASSWORD))


class FakeHandler:
    """最小可用的 Handler 替身：只提供 do_GET/do_POST 依赖的属性与方法。"""

    def __init__(self, path, body=b"", headers=None, client=("192.168.100.50", 12345)):
        self.path = path
        self.headers = dict(headers or {})
        self.client_address = client
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.close_connection = False
        self.json_out = None
        self.status_out = None
        self.headers_out = []
        if body:
            self.headers.setdefault("Content-Length", str(len(body)))

    def send_json(self, data, status=200):
        self.json_out = (data, status)

    def send_response(self, code):
        self.status_out = code

    def send_header(self, k, v):
        self.headers_out.append((k, v))

    def end_headers(self):
        pass

    # 绑定真实方法
    do_GET = server.Handler.do_GET
    do_POST = server.Handler.do_POST
    _client_ip = server.Handler._client_ip
    _lookup_mac = server.Handler._lookup_mac
    _read_whitelist = server.Handler._read_whitelist
    _write_whitelist = server.Handler._write_whitelist


def auth_headers(token):
    return {"Cookie": "session=" + token}


class TestS2ClientIp(unittest.TestCase):
    def test_loopback_trusts_x_real_ip(self):
        h = FakeHandler("/", headers={"X-Real-IP": "192.168.100.77"},
                        client=("127.0.0.1", 1))
        self.assertEqual(h._client_ip(), "192.168.100.77")

    def test_direct_client_cannot_spoof(self):
        h = FakeHandler("/", headers={"X-Real-IP": "1.2.3.4"},
                        client=("192.168.100.50", 1))
        self.assertEqual(h._client_ip(), "192.168.100.50")

    def test_login_lockout_is_per_real_ip(self):
        server._LOGIN_FAILS.clear()
        body = b"username=admin&password=wrong"
        for _ in range(server.LOGIN_MAX_FAILS):
            h = FakeHandler("/api/login", body,
                            headers={"X-Real-IP": "10.0.0.1"},
                            client=("127.0.0.1", 1))
            h.do_POST()
        self.assertGreater(server._login_wait("10.0.0.1"), 0)
        # 另一个真实 IP 不受牵连（旧 bug：全部记到 127.0.0.1 上锁死全员）
        self.assertEqual(server._login_wait("10.0.0.2"), 0)
        self.assertNotIn("127.0.0.1", server._LOGIN_FAILS)
        server._LOGIN_FAILS.clear()

    def test_login_success_sets_session(self):
        body = ("username=admin&password=" + PASSWORD).encode()
        h = FakeHandler("/api/login", body, client=("192.168.100.50", 1))
        h.do_POST()
        self.assertEqual(h.status_out, 302)
        cookie = [v for k, v in h.headers_out if k == "Set-Cookie"]
        self.assertTrue(cookie and cookie[0].startswith("session="))


class TestS5PublicEndpoints(unittest.TestCase):
    def test_public_status_minimal(self):
        h = FakeHandler("/api/status")
        h.do_GET()
        data, status = h.json_out
        self.assertEqual(status, 200)
        self.assertEqual(set(data.keys()), {"enabled", "video", "opacity", "muted"})

    def test_videos_requires_auth(self):
        h = FakeHandler("/api/videos")
        h.do_GET()
        self.assertEqual(h.status_out, 302)
        loc = [v for k, v in h.headers_out if k == "Location"]
        self.assertTrue(loc and loc[0].startswith("/login"))

    def test_videos_authed_has_library(self):
        token = server._session_new()
        h = FakeHandler("/api/videos", headers=auth_headers(token))
        h.do_GET()
        data, status = h.json_out
        self.assertEqual(status, 200)
        self.assertIn("videos", data)
        self.assertIn("video_dir", data)
        self.assertEqual(data["video_dir"], VIDEOS)

    def test_cors_origin_allowlist(self):
        base = {"Host": "192.168.100.1:8686"}
        self.assertEqual(
            server._cors_allowed_origin(dict(base, Origin="http://192.168.100.1")),
            "http://192.168.100.1")
        self.assertEqual(
            server._cors_allowed_origin(dict(base, Origin="https://192.168.100.1")),
            "https://192.168.100.1")
        self.assertIsNone(server._cors_allowed_origin(dict(base, Origin="http://evil.com")))
        self.assertIsNone(server._cors_allowed_origin(dict(base, Origin="http://192.168.100.1:8080")))
        self.assertIsNone(server._cors_allowed_origin(dict(base)))


class TestS4PathTraversal(unittest.TestCase):
    def setUp(self):
        self.token = server._session_new()
        # Windows 下创建符号链接可能无权限；本组测试只关心文件名消毒
        self._orig_symlink = server.ensure_symlink
        server.ensure_symlink = lambda: None

    def tearDown(self):
        server.ensure_symlink = self._orig_symlink

    def _post(self, payload):
        body = json.dumps(payload).encode()
        h = FakeHandler("/api/select", body, headers=auth_headers(self.token))
        h.path = "/api/select"
        h.do_POST()
        return h

    def test_select_rejects_traversal(self):
        h = self._post({"video": "../secret.mp4"})
        data, status = h.json_out
        self.assertEqual(status, 400)
        self.assertFalse(data["success"])
        self.assertNotIn("..", server.load_config().get("video", ""))

    def test_select_accepts_plain_name(self):
        h = self._post({"video": "clip.mp4"})
        data, status = h.json_out
        self.assertEqual(status, 200)
        self.assertTrue(data["success"])
        self.assertEqual(server.load_config()["video"], "clip.mp4")

    def test_select_non_string_rejected(self):
        h = self._post({"video": {"a": 1}})
        _, status = h.json_out
        self.assertEqual(status, 400)

    def test_enable_rejects_traversal(self):
        body = json.dumps({"video": "../secret.mp4"}).encode()
        h = FakeHandler("/api/enable", body, headers=auth_headers(self.token))
        h.do_POST()
        self.assertNotIn("..", server.load_config().get("video", ""))

    def test_delete_basename_only(self):
        ok, msg = server.delete_video("../secret.mp4")
        # basename 后是 secret.mp4，不在视频目录内 → 找不到，绝不会删到目录外
        self.assertFalse(ok)
        self.assertTrue(os.path.exists(os.path.join(APP, "secret.mp4")))


class TestS1FrontendEscaping(unittest.TestCase):
    def test_escape_helper_present_and_used(self):
        fe = server.FRONTEND
        self.assertIn("function escapeHtml", fe)
        self.assertIn("${escapeHtml(v.name)}", fe)
        self.assertIn('alt="${escapeHtml(v.name)}"', fe)
        self.assertIn("escapeHtml(item.name)", fe)
        # 旧的不安全拼接不应再出现
        self.assertNotIn("<div class=\"video-name\">${v.name}</div>", fe)
        self.assertNotIn("+ item.name +", fe)

    def test_frontend_uses_authed_library_endpoint(self):
        self.assertIn("api('/api/videos')", server.FRONTEND)


class TestV1101MalformedRequest(unittest.TestCase):
    """v1.10.1：畸形请求在 parse_request 阶段就 send_error，此时 self.headers 尚不存在，
    end_headers 里的 CORS 逻辑不得抛 AttributeError（生产日志里公网扫描器反复触发）。"""

    def _bare_handler(self):
        h = server.Handler.__new__(server.Handler)
        h.request_version = "HTTP/1.1"
        h._headers_buffer = []
        h.wfile = io.BytesIO()
        # 故意不设置 h.headers，模拟 parse_request 失败现场
        return h

    def test_end_headers_without_headers_attr(self):
        h = self._bare_handler()
        server.Handler.end_headers(h)  # 不应抛异常
        self.assertNotIn(b"Access-Control-Allow-Origin", h.wfile.getvalue())

    def test_cors_helper_accepts_none(self):
        self.assertIsNone(server._cors_allowed_origin(None))

    def test_end_headers_with_origin_still_works(self):
        h = self._bare_handler()
        h.headers = {"Origin": "http://192.168.100.1", "Host": "192.168.100.1:8686"}
        server.Handler.end_headers(h)
        self.assertIn(b"Access-Control-Allow-Origin: http://192.168.100.1",
                      h.wfile.getvalue())

    def test_watchdog_default_interval(self):
        self.assertEqual(server.WATCHDOG_INTERVAL, 10)


if __name__ == "__main__":
    unittest.main(verbosity=2)