"""可靠性打磨回归测试：轮转日志、ROUTE_TARGETS 去重、网页作者提取、启动脚本检查。"""

import io
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import channels  # noqa: E402
import inbox  # noqa: E402
import logutil  # noqa: E402
from sources import web  # noqa: E402


class LogUtilTest(unittest.TestCase):
    def test_tees_stdout_and_stderr_and_restores_on_teardown(self):
        fake_out = io.StringIO()
        fake_err = io.StringIO()

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "inbox.log"
            with patch.object(sys, "stdout", fake_out), patch.object(sys, "stderr", fake_err):
                handle = logutil.setup_file_logging(log_path, max_bytes=1024 * 1024, backup_count=2)
                try:
                    print("hello stdout")
                    print("[feishu] tagged line")
                    print("hello stderr", file=sys.stderr)
                finally:
                    handle.teardown()

                # teardown 后恢复原流
                self.assertIs(sys.stdout, fake_out)
                self.assertIs(sys.stderr, fake_err)

            # 控制台原样收到输出
            self.assertEqual(fake_out.getvalue(), "hello stdout\n[feishu] tagged line\n")
            self.assertEqual(fake_err.getvalue(), "hello stderr\n")

            # 文件收到 stdout/stderr 且无多余空行
            lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 3)
            self.assertTrue(lines[0].endswith("hello stdout"))
            self.assertEqual(lines[1], "[feishu] tagged line")
            self.assertTrue(lines[2].endswith("hello stderr"))

    def test_rotates_when_max_bytes_exceeded_and_respects_backup_count(self):
        fake_out = io.StringIO()
        fake_err = io.StringIO()

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "inbox.log"
            with patch.object(sys, "stdout", fake_out), patch.object(sys, "stderr", fake_err):
                with logutil.setup_file_logging(log_path, max_bytes=200, backup_count=2):
                    for i in range(40):
                        print(f"[test] line-{i:02d} " + ("x" * 30))

            self.assertTrue(log_path.exists())
            self.assertTrue((Path(tmp) / "inbox.log.1").exists())
            self.assertTrue((Path(tmp) / "inbox.log.2").exists())
            self.assertFalse((Path(tmp) / "inbox.log.3").exists())

    def test_handles_none_streams_like_pythonw(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "inbox.log"
            with patch.object(sys, "stdout", None), patch.object(sys, "stderr", None):
                with logutil.setup_file_logging(log_path, max_bytes=4096, backup_count=1):
                    print("pythonw stdout")
                    print("pythonw stderr", file=sys.stderr)
                self.assertIsNone(sys.stdout)
                self.assertIsNone(sys.stderr)

            content = log_path.read_text(encoding="utf-8")
            self.assertIn("pythonw stdout", content)
            self.assertIn("pythonw stderr", content)

    def test_thread_safe_concurrent_writes(self):
        fake_out = io.StringIO()
        fake_err = io.StringIO()
        errors = []

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "inbox.log"
            with patch.object(sys, "stdout", fake_out), patch.object(sys, "stderr", fake_err):
                with logutil.setup_file_logging(log_path, max_bytes=1024, backup_count=3):
                    def worker(idx):
                        try:
                            for n in range(15):
                                print(f"[t{idx}] msg-{n}")
                        except Exception as exc:  # noqa: BLE001
                            errors.append(exc)

                    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
                    for t in threads:
                        t.start()
                    for t in threads:
                        t.join()

            self.assertEqual(errors, [])
            self.assertTrue(log_path.exists())

    def test_bot_logging_can_be_disabled_via_env(self):
        with patch.dict(os.environ, {"LOG_FILE": "off"}):
            self.assertIsNone(inbox._setup_bot_logging())


class DeduplicationTest(unittest.TestCase):
    def test_route_targets_shared_with_channels(self):
        self.assertIs(inbox.ROUTE_TARGETS, channels.ROUTE_TARGETS)


class WebAuthorFallbackTest(unittest.TestCase):
    def test_web_body_extracts_meta_author_content(self):
        self.assertIn('meta[name="author"]', web._WEB_BODY)
        self.assertIn(".content", web._WEB_BODY)
        self.assertNotIn('pick(\'meta[name="author"]\') ? "" : ""', web._WEB_BODY)

    def test_browser_fallback_uses_browser_author_when_trafilatura_has_none(self):
        resp = Mock()
        resp.content = b"<html><head><title>Short</title></head><body>hi</body></html>"
        resp.apparent_encoding = "utf-8"

        meta = Mock(title="Meta Title", author=None)
        browser_data = {
            "title": "Browser Title",
            "author": "  Ada Lovelace  ",
            "text": "A" * 300,
        }

        with (
            patch.object(web.requests, "get", return_value=resp),
            patch.object(web.trafilatura, "extract", return_value=""),
            patch.object(web.trafilatura, "extract_metadata", return_value=meta),
            patch.object(web, "browser", return_value=browser_data),
        ):
            result = web.fetch_page("https://example.com/post")

        self.assertEqual(result["author"], "Ada Lovelace")
        self.assertEqual(result["extra"]["extractor"], "browser-fallback")

    def test_browser_fallback_preserves_trafilatura_author_when_present(self):
        resp = Mock()
        resp.content = b"<html><body>hi</body></html>"
        resp.apparent_encoding = "utf-8"

        meta = Mock(title="Meta Title", author="Grace Hopper")
        browser_data = {
            "title": "Browser Title",
            "author": "Other Author",
            "text": "B" * 300,
        }

        with (
            patch.object(web.requests, "get", return_value=resp),
            patch.object(web.trafilatura, "extract", return_value=""),
            patch.object(web.trafilatura, "extract_metadata", return_value=meta),
            patch.object(web, "browser", return_value=browser_data),
        ):
            result = web.fetch_page("https://example.com/post")

        self.assertEqual(result["author"], "Grace Hopper")


class LauncherScriptsTest(unittest.TestCase):
    def test_vbs_is_strictly_ascii_and_does_not_redirect_log(self):
        text = (ROOT / "start-inbox.vbs").read_text(encoding="utf-8")
        self.assertTrue(all(ord(ch) < 128 for ch in text))
        self.assertNotIn(">> inbox.log", text)

    def test_bat_prefers_venv_and_does_not_redirect_log(self):
        text = (ROOT / "start-inbox.bat").read_text(encoding="utf-8")
        self.assertIn(r".venv\Scripts\python.exe", text)
        self.assertNotIn(">> inbox.log", text)


if __name__ == "__main__":
    unittest.main()
