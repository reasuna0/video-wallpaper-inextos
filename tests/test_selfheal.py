# -*- coding: utf-8 -*-
"""v1.10.0 OTA 自愈 + 注入加固回归测试（R2/L4）。
全部在临时目录中运行。运行: python tests/test_selfheal.py
"""
import os
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="vw-heal-test-")
os.environ["VW_APP_DIR"] = os.path.join(_TMP, "app")
os.environ["VW_WWW_DIR"] = os.path.join(_TMP, "www")
os.environ["VW_WHITELIST_FILE"] = os.path.join(_TMP, "whitelist-macs.txt")
os.environ["VW_ROCEOS_DB"] = os.path.join(_TMP, "nonexistent.db")
os.environ["VW_PORT"] = "18687"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # noqa: E402

APP = os.environ["VW_APP_DIR"]
WWW = os.environ["VW_WWW_DIR"]
VIDEOS = os.path.join(APP, "videos")
os.makedirs(VIDEOS, exist_ok=True)
os.makedirs(WWW, exist_ok=True)
with open(os.path.join(VIDEOS, "clip.mp4"), "wb") as f:
    f.write(b"\x00" * 16)

ORIGINAL = ("<html><head><title>RoceOS</title></head>"
            "<body><div id='root'></div></body></html>")
ORIGINAL_ATTR = ("<html><head></head>"
                 "<body class=\"dark\" data-theme=\"night\"><div id='root'></div></body></html>")
OTA_NEW = ("<html><head><title>RoceOS v2</title>"
           "<script src=\"/assets/index-NEWHASH.js\"></script></head>"
           "<body class=\"updated\"><div id='root'></div></body></html>")


def legacy_inject(original):
    """复刻 v1.9.0 的无标记注入形态，用于兼容性测试。"""
    css = ("<style>\n      html, body { margin: 0; padding: 0; background: #000 !important; }\n"
           "      #video-bg { position: fixed; opacity: 1.0; }\n    </style>")
    video = ('<video id="video-bg" src="/assets/wallpapers/clip.mp4" autoplay muted loop playsinline></video>')
    script = ("<script>\n(function() {\n  var API_BASE = 'http://' + window.location.hostname + ':8686';\n"
              "  function checkWallpaper() { fetch(API_BASE + '/api/status'); }\n"
              "  checkWallpaper();\n  setInterval(checkWallpaper, 1000);\n})();\n</script>")
    html = original.replace('</head>', css + '\n  </head>')
    html = html.replace('<body>', '<body>\n    ' + video + '\n    ' + script, 1)
    return html


class SelfHealTestBase(unittest.TestCase):
    def setUp(self):
        self._orig_symlink = server.ensure_symlink
        server.ensure_symlink = lambda: None  # Windows 符号链接权限问题，与本测试无关
        for p in (server.INDEX_FILE, server.BACKUP_FILE, server.GLOBAL_CONFIG_FILE):
            if os.path.exists(p):
                os.remove(p)
        cfg = os.path.join(VIDEOS, ".video-wallpaper-config.json")
        if os.path.exists(cfg):
            os.remove(cfg)
        self.write_index(ORIGINAL)

    def tearDown(self):
        server.ensure_symlink = self._orig_symlink

    def write_index(self, content):
        with open(server.INDEX_FILE, "w", encoding="utf-8") as f:
            f.write(content)

    def read_index(self):
        with open(server.INDEX_FILE, encoding="utf-8") as f:
            return f.read()

    def read_backup(self):
        with open(server.BACKUP_FILE, encoding="utf-8") as f:
            return f.read()


class TestInjectionHardening(SelfHealTestBase):
    def test_enable_injects_once_with_markers(self):
        self.assertTrue(server.enable_wallpaper())
        html = self.read_index()
        self.assertEqual(html.count('id="video-bg"'), 1)
        self.assertIn(server.INJECT_START, html)
        self.assertIn(server.INJECT_END, html)
        self.assertEqual(self.read_backup(), ORIGINAL)

    def test_re_enable_is_idempotent(self):
        server.enable_wallpaper()
        server.enable_wallpaper()
        server.enable_wallpaper()
        self.assertEqual(self.read_index().count('id="video-bg"'), 1)

    def test_body_with_attributes(self):
        self.write_index(ORIGINAL_ATTR)
        self.assertTrue(server.enable_wallpaper())
        html = self.read_index()
        self.assertIn('<body class="dark" data-theme="night">', html)
        self.assertEqual(html.count('id="video-bg"'), 1)

    def test_no_backup_legacy_no_double_injection(self):
        # v1.9.0 旧注入 + 备份缺失：旧代码会把已注入页面当原始页面再注入一次
        self.write_index(legacy_inject(ORIGINAL))
        self.assertTrue(server.enable_wallpaper())
        html = self.read_index()
        self.assertEqual(html.count('id="video-bg"'), 1)
        self.assertEqual(html.count('checkWallpaper();'), 1)
        self.assertNotIn('id="video-bg"', self.read_backup())

    def test_strip_legacy_restores_original(self):
        self.assertEqual(server._strip_injection(legacy_inject(ORIGINAL)), ORIGINAL)

    def test_strip_new_restores_original(self):
        server.enable_wallpaper()
        self.assertEqual(server._strip_injection(self.read_index()), ORIGINAL)

    def test_disable_without_backup_strips(self):
        server.enable_wallpaper()
        os.remove(server.BACKUP_FILE)
        self.assertTrue(server.disable_wallpaper())
        self.assertEqual(self.read_index(), ORIGINAL)
        self.assertFalse(server.load_config()["enabled"])

    def test_disable_legacy_without_backup_strips(self):
        self.write_index(legacy_inject(ORIGINAL))
        self.assertTrue(server.disable_wallpaper())
        self.assertEqual(self.read_index(), ORIGINAL)

    def test_no_body_tag_does_not_corrupt(self):
        bad = "<html><head></head><div>no body tag</div></html>"
        self.write_index(bad)
        self.assertFalse(server.enable_wallpaper())
        self.assertEqual(self.read_index(), bad)


class TestWatchdog(SelfHealTestBase):
    def test_ota_overwrite_auto_reinject(self):
        server.enable_wallpaper()
        # 模拟 OTA：index.html 被系统更新覆盖为全新页面（注入丢失）
        self.write_index(OTA_NEW)
        self.assertFalse(server.is_enabled())
        self.assertTrue(server.watchdog_once())
        html = self.read_index()
        self.assertIn('id="video-bg"', html)
        self.assertIn('index-NEWHASH.js', html)  # 新版页面内容保留
        self.assertEqual(html.count('id="video-bg"'), 1)
        # 备份应更新为 OTA 后的新原始页面，而不是旧版
        self.assertEqual(self.read_backup(), OTA_NEW)

    def test_watchdog_noop_when_disabled(self):
        self.write_index(OTA_NEW)
        self.assertFalse(server.watchdog_once())
        self.assertEqual(self.read_index(), OTA_NEW)

    def test_watchdog_noop_when_healthy(self):
        server.enable_wallpaper()
        before = self.read_index()
        self.assertFalse(server.watchdog_once())
        self.assertEqual(self.read_index(), before)

    def test_watchdog_heals_after_repeated_ota(self):
        server.enable_wallpaper()
        for i in range(3):
            self.write_index(OTA_NEW.replace("v2", "v%d" % (i + 2)))
            self.assertTrue(server.watchdog_once())
            self.assertEqual(self.read_index().count('id="video-bg"'), 1)


class TestInjectionVersioning(SelfHealTestBase):
    """v1.10.2：注入带版本号，watchdog 自动升级旧版注入（适配新 OTA 原生背景层）。"""

    def _v1_inject(self, original):
        """复刻 v1.10.0/v1.10.1 的无版本标记注入形态：
        用当前 enable 生成注入后，把标记降级为 v1 形态。"""
        self.write_index(original)
        server.enable_wallpaper()
        injected = self.read_index()
        return injected.replace(server.INJECT_START, "<!-- video-wallpaper:start -->")

    def test_version_detection(self):
        self.assertIsNone(server._injection_version(ORIGINAL))
        self.assertEqual(server._injection_version(legacy_inject(ORIGINAL)), 1)
        self.assertEqual(server._injection_version("<!-- video-wallpaper:start -->x<!-- video-wallpaper:end -->"), 1)
        self.assertEqual(server._injection_version(server.INJECT_START), server.INJECT_VERSION)

    def test_css_hides_native_background_layer(self):
        server.enable_wallpaper()
        html = self.read_index()
        # 2026-12 OTA 原生桌面背景层必须被隐藏，否则盖住注入视频导致黑屏
        self.assertIn(
            'div.relative.w-full.h-full.overflow-hidden > div.absolute.inset-0[style*="background"]',
            html)
        self.assertIn("display: none !important", html)
        # 回归（v1.10.2 事故）：不能存在不带 [style*="background"] 限定的裸选择器——
        # 桌面图标层（Jw）与背景层同为 absolute inset-0 兄弟节点，裸选择器会把图标一起藏掉
        self.assertNotIn(
            "div.absolute.inset-0 { display: none", html)

    def test_watchdog_upgrades_v1_injection(self):
        v1 = self._v1_inject(ORIGINAL)
        self.write_index(v1)
        # 配置已是 enabled（enable_wallpaper 已写入），旧注入应被自动升级
        self.assertTrue(server.watchdog_once())
        html = self.read_index()
        self.assertIn(server.INJECT_START, html)
        self.assertIn("div.relative.w-full.h-full.overflow-hidden", html)
        self.assertEqual(html.count('id="video-bg"'), 1)
        self.assertEqual(self.read_backup(), ORIGINAL)

    def test_watchdog_upgrades_legacy_unmarked_injection(self):
        self.write_index(legacy_inject(ORIGINAL))
        cfg = server.load_config()
        cfg["enabled"] = True
        cfg["video"] = "clip.mp4"
        server.save_config(cfg)
        self.assertTrue(server.watchdog_once())
        html = self.read_index()
        self.assertIn(server.INJECT_START, html)
        self.assertEqual(html.count('id="video-bg"'), 1)

    def test_watchdog_noop_on_current_version(self):
        server.enable_wallpaper()
        before = self.read_index()
        self.assertFalse(server.watchdog_once())
        self.assertEqual(self.read_index(), before)

    def test_strip_versioned_marker_restores_original(self):
        server.enable_wallpaper()
        self.assertEqual(server._strip_injection(self.read_index()), ORIGINAL)

    def test_strip_mixed_versions(self):
        # 页面里同时存在 v1 标记块与 v2 标记块（异常场景）也能全部剥离
        server.enable_wallpaper()
        html = self.read_index().replace(server.INJECT_START, "<!-- video-wallpaper:start -->", 1)
        self.assertEqual(server._strip_injection(html), ORIGINAL)


if __name__ == "__main__":
    unittest.main(verbosity=2)