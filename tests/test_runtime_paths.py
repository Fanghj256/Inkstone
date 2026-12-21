"""仅使用临时程序目录和用户目录，不启动任何收信线程。"""

import errno
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import feishu
import inbox
import manage
import runtime_paths as paths


class RuntimePathsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "src"
        self.root.mkdir()
        self.data = self.home / "data"
        self.enterContext(patch.object(paths, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, clear=True, USERPROFILE=str(self.home),
                                     HOME=str(self.home), INKSTONE_DATA_DIR=str(self.data)))
        self.old = self.root / paths.STATE_NAME
        self.new = self.data / paths.STATE_NAME
        self.state = {"oc_work": 123, "_confirmed_user_chats": ["oc_work"],
                      "_backfill_ms": {"oc_work": 8}, "_live_done": {"oc_work": {"id": 456}}}
        self.raw = json.dumps(self.state, indent=3).encode()

    def test_platform_defaults_are_lazy(self):
        os.environ["INKSTONE_DATA_DIR"] = "   "
        for platform, env, expected in (
            ("win32", {}, "AppData/Local/Inkstone"),
            ("win32", {"LOCALAPPDATA": " "}, "AppData/Local/Inkstone"),
            ("win32", {"LOCALAPPDATA": str(self.home / "local")}, "local/Inkstone"),
            ("darwin", {}, "Library/Application Support/Inkstone"),
            ("linux", {}, ".local/share/inkstone"),
            ("linux", {"XDG_DATA_HOME": str(self.home / "xdg")}, "xdg/inkstone"),
            ("freebsd", {"XDG_DATA_HOME": " "}, ".local/share/inkstone"),
        ):
            with self.subTest(platform=platform, env=env), patch.object(sys, "platform", platform), \
                    patch.dict(os.environ, env):
                self.assertEqual(paths.data_dir(), self.home / expected)
                self.assertFalse(paths.data_dir().exists())

    def test_overrides(self):
        for raw, expected in (("  " + str(self.data) + " ", self.data),
                              ("~/data", self.data), ("$HOME/data", self.data),
                              ("nested/../data", self.root / "data")):
            os.environ["INKSTONE_DATA_DIR"] = raw
            self.assertEqual(paths.data_dir(), expected)

    def test_env_loaded_after_import_and_shared_by_all_entries(self):
        del os.environ["INKSTONE_DATA_DIR"]
        env = self.root / ".env"
        env.write_text("INKSTONE_DATA_DIR=../data\nTOKEN=dont-print-me\n", encoding="utf8")
        inbox.tg.load_env(env)
        with patch.object(inbox, "_run_bot", side_effect=lambda: feishu._save_state(self.state)):
            inbox.run_bot()
        log = (self.data / "inbox.log").read_text(encoding="utf8")
        self.assertIn(str(self.data / "inbox.log"), log)
        self.assertIn("运行数据目录", log)
        self.assertNotIn("dont-print-me", log)
        self.assertEqual(feishu._load_state(), self.state)
        with patch.object(manage, "git", return_value=SimpleNamespace(stdout="")), \
                patch("builtins.print") as output:
            manage.cmd_check(SimpleNamespace(kb=str(self.root)))
            output.assert_any_call(f"运行数据目录：{self.data}", flush=True)
            output.assert_any_call(f"日志文件：{self.data / 'inbox.log'}", flush=True)
        self.assertEqual(list(self.root.iterdir()), [env])

    def test_explicit_log_and_process_environment_win(self):
        env = self.root / ".env"
        env.write_text("INKSTONE_DATA_DIR=ignored\n", encoding="utf8")
        inbox.tg.load_env(env)
        self.assertEqual(paths.data_dir(), self.data)
        os.environ["LOG_FILE"] = str(self.home / "custom.log")
        self.assertEqual(paths.log_file(), self.home / "custom.log")
        os.environ["LOG_FILE"] = "off"
        self.assertIsNone(paths.log_file())

    def test_cross_volume_copy_and_flush(self):
        self.old.write_bytes(self.raw)
        replace = os.replace

        def same_volume_only(src, dst):
            if Path(src).parent != Path(dst).parent:
                raise OSError(errno.EXDEV, "cross-device")
            self.assertTrue(sync.called)
            self.assertEqual(Path(src).read_bytes(), self.raw)
            self.assertTrue(self.old.exists())
            replace(src, dst)

        with patch("os.replace", side_effect=same_volume_only) as publish, \
                patch("os.fsync", wraps=os.fsync) as sync, patch("builtins.print") as output:
            self.assertEqual(feishu._load_state(), self.state)
            publish.assert_called_once()
            self.assertIn("已自动将旧版飞书同步记录迁移", str(output.call_args))
        self.assertFalse(self.old.exists())
        self.assertEqual(self.new.read_bytes(), self.raw)
        self.assertEqual(feishu.summary_targets(), ["oc_work"])

    def test_existing_target_wins(self):
        self.old.write_bytes(self.raw)
        self.data.mkdir()
        self.new.write_bytes(b'{"oc_work": 999}')
        self.assertEqual(feishu._load_state(), {"oc_work": 999})
        self.assertEqual(self.old.read_bytes(), self.raw)
        self.assertEqual(self.new.read_bytes(), b'{"oc_work": 999}')

    def test_target_created_during_copy_wins(self):
        self.old.write_bytes(self.raw)
        with patch("os.fsync", side_effect=lambda fd: self.new.write_bytes(b'{"oc_work": 999}')):
            self.assertEqual(feishu._load_state(), {"oc_work": 999})
        self.assertEqual(self.old.read_bytes(), self.raw)
        self.assertEqual(list(self.data.iterdir()), [self.new])

    def test_changed_source_is_retained(self):
        self.old.write_bytes(self.raw)
        with patch("os.fsync", side_effect=lambda fd: self.old.write_bytes(b'{"oc_work": 999}')):
            self.assertEqual(feishu._load_state(), self.state)
        self.assertEqual(self.old.read_bytes(), b'{"oc_work": 999}')
        self.assertEqual(self.new.read_bytes(), self.raw)

    def test_same_directory_is_noop(self):
        self.old.write_bytes(self.raw)
        os.environ["INKSTONE_DATA_DIR"] = "."
        with patch("os.replace") as replace:
            self.assertEqual(feishu._load_state(), self.state)
            replace.assert_not_called()
        self.assertEqual(self.old.read_bytes(), self.raw)

    def test_cleanup_denied_keeps_both(self):
        self.old.write_bytes(self.raw)
        unlink = Path.unlink

        def locked(path, **kwargs):
            if path == self.old:
                raise PermissionError()
            unlink(path, **kwargs)

        with patch.object(Path, "unlink", locked), patch("builtins.print") as output:
            self.assertEqual(feishu._load_state(), self.state)
            self.assertIn("手动删除", str(output.call_args))
        self.assertEqual(self.old.read_bytes(), self.new.read_bytes())
        self.assertEqual(feishu._load_state(), self.state)

    def test_failed_migration_preserves_progress_for_retry(self):
        self.old.write_bytes(self.raw)
        for operation in ("pathlib.Path.read_bytes", "os.fsync", "os.replace"):
            with self.subTest(operation=operation), patch(operation, side_effect=PermissionError()), \
                    patch("builtins.print") as output:
                self.assertEqual(feishu.startup_state(), {})
                self.assertIn("保留原文件", str(output.call_args))
                feishu._confirm_user_chat("oc_other")
            self.assertEqual(self.old.read_bytes(), self.raw)
            self.assertEqual(list(self.data.glob("*")), [])
        self.assertEqual(feishu._load_state(), self.state)

    def test_corruption_does_not_reset_checkpoint(self):
        for raw in (b"broken", b"[]", b"\xff"):
            self.old.write_bytes(raw)
            with patch("builtins.print"):
                self.assertEqual(feishu.startup_state(), {})
                with self.assertRaises(OSError):
                    feishu._recover_chat(self.home, "oc_work", 999999)
            self.assertEqual(self.old.read_bytes(), raw)
            self.assertFalse(self.new.exists())

    def test_concurrent_migration_and_updates(self):
        self.old.write_bytes(self.raw)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(feishu._confirm_user_chat, ["oc_a", "oc_b", "oc_c", "oc_d"]))
        self.state["_confirmed_user_chats"] = ["oc_a", "oc_b", "oc_c", "oc_d", "oc_work"]
        self.assertEqual(feishu._load_state(), self.state)
        self.assertFalse(self.old.exists())
