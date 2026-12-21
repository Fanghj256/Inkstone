"""仅使用临时程序目录和用户目录，不启动任何收信线程。"""

import errno
import json
import os
import subprocess
import sys
import tempfile
import traceback
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import feishu
import inbox
import manage
import runtime_paths as paths


PUBLISH = "os.rename" if os.name == "nt" else "os.link"


class RuntimePathsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "src"
        self.root.mkdir()
        self.data = self.home / "data"
        self.enterContext(patch.object(paths, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, clear=True, USERPROFILE=str(self.home),
                                     HOME=str(self.home), INKSTONE_DATA_DIR=str(self.data)))
        self.lock = self.data / "feishu_state.json.lock"
        self.old = self.root / paths.STATE_NAME
        self.new = self.data / paths.STATE_NAME
        self.state = {"oc_work": 123, "_confirmed_user_chats": ["oc_work"],
                      "_backfill_ms": {"oc_work": 8}, "_live_done": {"oc_work": {"id": 456}}}
        self.raw = json.dumps(self.state, indent=3).encode()

    def test_platform_defaults_are_lazy(self):
        os.environ["INKSTONE_DATA_DIR"] = "   "
        for platform, env, expected in (
            ("win32", {"LOCALAPPDATA": "relative"}, "AppData/Local/Inkstone"),
            ("linux", {"XDG_DATA_HOME": "relative"}, ".local/share/inkstone"),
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
        publish_file = os.rename if os.name == "nt" else os.link

        def same_volume_only(src, dst):
            if Path(src).parent != Path(dst).parent:
                raise OSError(errno.EXDEV, "cross-device")
            self.assertTrue(sync.called)
            self.assertEqual(Path(src).read_bytes(), self.raw)
            self.assertTrue(self.old.exists())
            publish_file(src, dst)

        with patch(PUBLISH, side_effect=same_volume_only) as publish, \
                patch("os.fsync", wraps=os.fsync) as sync, patch("builtins.print") as output:
            self.assertEqual(feishu._load_state(), self.state)
            publish.assert_called_once()
            self.assertIn("已自动将旧版飞书同步记录迁移", str(output.call_args))
        self.assertEqual(self.old.read_bytes(), self.raw)
        self.assertEqual(self.new.read_bytes(), self.raw)
        self.assertEqual(feishu.summary_targets(), ["oc_work"])

    def test_existing_target_wins(self):
        self.old.write_bytes(self.raw)
        self.data.mkdir()
        self.new.write_bytes(b'{"oc_work": 999}')
        self.assertEqual(feishu._load_state(), {"oc_work": 999})
        self.assertEqual(self.old.read_bytes(), self.raw)
        self.assertEqual(self.new.read_bytes(), b'{"oc_work": 999}')

    def test_target_created_at_publication_wins(self):
        self.old.write_bytes(self.raw)
        publish = os.rename if os.name == "nt" else os.link

        def race(src, dst):
            self.new.write_bytes(b'{"oc_work": 999}')
            publish(src, dst)

        with patch(PUBLISH, side_effect=race) as call:
            self.assertEqual(feishu._load_state(), {"oc_work": 999})
            call.assert_called_once()
        self.assertEqual(self.old.read_bytes(), self.raw)
        self.assertEqual(set(self.data.iterdir()), {self.new, self.lock})

    def test_source_updated_at_cleanup_is_retained(self):
        self.old.write_bytes(self.raw)
        unlink = Path.unlink

        def race(path, **kwargs):
            # 目标已发布，旧进程在清理临时文件时更新原件。
            if self.new.exists():
                self.old.write_bytes(b'{"oc_work": 999}')
            unlink(path, **kwargs)

        with patch.object(Path, "unlink", race):
            self.assertEqual(feishu._load_state(), self.state)
        self.assertEqual(self.old.read_bytes(), b'{"oc_work": 999}')
        self.assertEqual(self.new.read_bytes(), self.raw)

    def test_same_directory_is_noop(self):
        self.old.write_bytes(self.raw)
        os.environ["INKSTONE_DATA_DIR"] = "."
        with patch(PUBLISH) as replace:
            self.assertEqual(feishu._load_state(), self.state)
            replace.assert_not_called()
        self.assertEqual(self.old.read_bytes(), self.raw)

    def test_cleanup_never_unlinks_source(self):
        self.old.write_bytes(self.raw)
        unlink = Path.unlink

        def locked(path, **kwargs):
            # 即使删除前再读一遍，旧进程仍能在 unlink 系统调用前写入。
            if path == self.old:
                self.old.write_bytes(b'{"oc_work": 999}')
            unlink(path, **kwargs)

        with patch.object(Path, "unlink", locked), patch("builtins.print") as output:
            self.assertEqual(feishu._load_state(), self.state)
            self.assertIn("手动删除", str(output.call_args))
        self.assertEqual(self.old.read_bytes(), self.new.read_bytes())
        self.assertEqual(feishu._load_state(), self.state)

    def test_failed_migration_preserves_progress_for_retry(self):
        self.old.write_bytes(self.raw)
        for operation in ("pathlib.Path.read_bytes", "os.fsync", PUBLISH):
            with self.subTest(operation=operation), patch(operation, side_effect=PermissionError()), \
                    patch("builtins.print") as output:
                self.assertEqual(feishu.startup_state(), {})
                self.assertIn("保留原文件", str(output.call_args))
                feishu._confirm_user_chat("oc_other")
            self.assertEqual(self.old.read_bytes(), self.raw)
            self.assertEqual(list(self.data.glob("*")), [self.lock])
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
        self.assertEqual(self.old.read_bytes(), self.raw)

    def test_quoted_paths_and_safe_variables(self):
        for raw in (' "%USERPROFILE%/data" ', "'$HOME/data'", f'"{self.data}"'):
            os.environ["INKSTONE_DATA_DIR"] = raw
            self.assertEqual(paths.data_dir(), self.data)
        os.environ["LOG_FILE"] = '"off"'
        self.assertIsNone(paths.log_file())

    def test_secret_references_rejected_and_literal_output_redacted(self):
        os.environ.update(TOKEN="private-token", FEISHU_APP_SECRET="private-secret")
        for raw in ("$TOKEN/run", "%FEISHU_APP_SECRET%/run", "$" + "{TOKEN}/run"):
            os.environ["INKSTONE_DATA_DIR"] = raw
            with self.assertRaises(ValueError) as error:
                paths.show_paths()
            self.assertNotIn("private-", str(error.exception))
        os.environ["INKSTONE_DATA_DIR"] = str(self.home / "private-token")
        os.environ["LOG_FILE"] = str(self.home / "private-secret.log")
        with patch("builtins.print") as output:
            paths.show_paths()
            self.old.write_bytes(self.raw)
            feishu._load_state()
        self.assertNotIn("private-", str(output.call_args_list))

    def test_failed_replace_cleans_unique_temps(self):
        feishu._save_state(self.state)
        with patch("os.replace", side_effect=PermissionError()) as replace:
            for _ in range(2):
                with self.assertRaises(PermissionError):
                    feishu._save_state({})
        first, second = replace.call_args_list
        self.assertNotEqual(first.args[0], second.args[0])
        self.assertEqual(set(self.data.iterdir()), {self.lock, self.new})
        self.assertEqual(feishu._load_state(), self.state)

    def test_process_waits_for_complete_transaction(self):
        script = """
import feishu, runtime_paths, sys
from pathlib import Path
runtime_paths.ROOT = Path(sys.argv[1])
print('ready', flush=True)
feishu._confirm_user_chat('oc_child')
print('done', flush=True)
"""
        with feishu._state_transaction():
            child = subprocess.Popen([sys.executable, "-B", "-c", script, str(self.root)],
                                     stdout=subprocess.PIPE, text=True)
            self.addCleanup(child.stdout.close)
            self.addCleanup(child.wait, 10)
            self.addCleanup(child.kill)
            self.assertEqual(child.stdout.readline().strip(), "ready")
            with self.assertRaises(subprocess.TimeoutExpired):
                child.wait(timeout=0.3)
            feishu._confirm_user_chat("oc_parent")
        self.assertEqual(child.wait(timeout=15), 0)
        self.assertEqual(child.stdout.readline().strip(), "done")
        self.assertEqual(feishu._load_state()[feishu._CONFIRMED], ["oc_child", "oc_parent"])

    def test_lock_directory_does_not_leak_in_errors(self):
        os.environ.update(TOKEN="fake-private", INKSTONE_DATA_DIR=str(self.home / "fake-private"))
        (paths.data_dir() / "feishu_state.json.lock").mkdir(parents=True)
        with patch("builtins.print") as output:
            self.assertEqual(feishu.startup_state(), {})
            feishu._confirm_user_chat("oc_work")
            self.assertEqual(feishu.summary_targets(), [])
        self.assertNotIn("fake-private", str(output.call_args_list))
        self.assertIn("跳过失败提醒", str(output.call_args_list))

    def test_log_initialization_and_state_errors_hide_secrets_in_tracebacks(self):
        os.environ.update(FEISHU_APP_SECRET="secret-part", SERVICE_API_KEY="private-part")
        folder = self.home / "secret-part" / "private-part"
        os.environ["INKSTONE_DATA_DIR"] = str(folder)
        (folder / "inbox.log").mkdir(parents=True)
        self.old.write_bytes(self.raw)
        for operation, action in (
            (None, inbox._setup_bot_logging),
            (PUBLISH, feishu._load_state),
            ("os.replace", lambda: feishu._save_state(self.state)),
            ("pathlib.Path.read_bytes", feishu._load_state),
        ):
            with self.subTest(operation=operation):
                try:
                    if operation:
                        with patch(operation, side_effect=PermissionError(13, "denied", str(folder))):
                            action()
                    else:
                        action()
                except OSError:
                    detail = traceback.format_exc()
                    self.assertNotIn("secret-part", detail)
                    self.assertNotIn("private-part", detail)
                else:
                    self.fail("expected simulated file error")

    def test_env_and_process_reject_bad_outer_quotes_consistently(self):
        env = self.root / ".env"
        for raw in ('"data', "data'", '"data\'', '""data""', '"\'data\'"'):
            with self.subTest(raw=raw):
                os.environ["INKSTONE_DATA_DIR"] = raw
                with self.assertRaises(ValueError):
                    paths.data_dir()
                del os.environ["INKSTONE_DATA_DIR"]
                env.write_text(f"INKSTONE_DATA_DIR={raw}\n", encoding="utf8")
                with self.assertRaises(ValueError):
                    inbox.tg.load_env(env)
                    paths.data_dir()
        env.write_text('INKSTONE_DATA_DIR="../data"\n', encoding="utf8")
        inbox.tg.load_env(env)
        self.assertEqual(paths.data_dir(), self.data)

    def test_relative_home_never_falls_back_to_cwd(self):
        os.environ.update(INKSTONE_DATA_DIR="", HOME="relative-secret", USERPROFILE="relative-secret",
                          LOCALAPPDATA="relative", XDG_DATA_HOME="relative")
        for platform in ("win32", "darwin", "linux"):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform):
                with self.assertRaisesRegex(ValueError, "绝对路径") as error:
                    paths.data_dir()
                self.assertNotIn("relative-secret", str(error.exception))

    def test_home_quotes_match_between_process_and_dotenv(self):
        env = self.root / ".env"
        profile = self.home / "test user"

        def resolve(source, key, raw):
            if source == "process":
                os.environ[key] = raw
            else:
                os.environ.pop(key, None)
                env.write_text(f"{key}={raw}\n", encoding="utf8")
                inbox.tg.load_env(env)
            return paths.data_dir()

        for platform, key, suffix in (
            ("win32", "USERPROFILE", "AppData/Local/Inkstone"),
            ("linux", "HOME", ".local/share/inkstone"),
            ("darwin", "HOME", "Library/Application Support/Inkstone"),
        ):
            for custom, expected in (("", profile / suffix), ("~/data", profile / "data")):
                for source in ("process", "dotenv"):
                    with (
                        self.subTest(platform=platform, custom=custom, source=source),
                        patch.object(sys, "platform", platform),
                        patch.dict(os.environ, INKSTONE_DATA_DIR=custom, LOCALAPPDATA="relative"),
                    ):
                        self.assertEqual(resolve(source, key, f'"{profile}"'), expected)
                        with self.assertRaisesRegex(ValueError, "外引号"):
                            resolve(source, key, f'{profile}"')

    def test_missing_home_variable_uses_system_home(self):
        del os.environ["HOME"], os.environ["USERPROFILE"]
        with patch.object(Path, "home", return_value=self.home) as fallback:
            os.environ["INKSTONE_DATA_DIR"] = "~/data"
            self.assertEqual(paths.data_dir(), self.data)
            fallback.assert_called_once_with()
