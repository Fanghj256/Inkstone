"""所有路径、网络、进程和启动项均隔离。"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import doctor
import manage
import runtime_paths as paths
import setup_cli
import tg
import windows_status as win

SECRET = "private-secret"
TOKEN = "private-token"
CHAT = "oc_private"
TENANT = "tenant-private"
AUTH = {"code": 0, "tenant_access_token": TENANT}
DENIED = {"code": 99991672, "msg": SECRET}


def page(*ids, cursor=None):
    return {"code": 0, "data": {"items": [{"chat_id": x} for x in ids],
                                "has_more": bool(cursor), "page_token": cursor}}


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = self.root / ".env"
        self.kb = self.root / "my kb"
        self.data = self.root / "data"
        self.kb.mkdir()
        self.enterContext(patch.object(paths, "ROOT", self.root))
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "SystemRoot", "COMSPEC") if k in os.environ}
        env.update({k: str(self.root) for k in ("TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")})
        self.enterContext(patch.dict(os.environ, env, clear=True))
        self.enterContext(patch("requests.sessions.Session.request", side_effect=AssertionError("network")))
        self.probe = self.enterContext(patch.object(win, "_probe", return_value={"processes": [], "entries": []}))
        self.output = []

    def assert_private(self):
        for secret in (SECRET, TOKEN, CHAT, TENANT):
            self.assertNotIn(secret, "\n".join(self.output))


class Wizard(Sandbox):
    def wizard(self, *answers):
        inputs = iter(answers)

        def read(prompt):
            self.output.append(prompt)
            value = next(inputs)
            if isinstance(value, BaseException):
                raise value
            return value

        code = setup_cli.initialize(read, self.output.append)
        self.assert_private()
        return code

    def values(self):
        return tg.parse_env(self.env.read_text(encoding="utf-8-sig"))

    def test_default_creates_template_and_repository(self):
        kb = self.root / "new kb"
        self.assertEqual(self.wizard(f'"{kb}"', "", "", "cli", SECRET, "", ""), 0)
        self.assertTrue((kb / "001-inbox" / "README.md").exists())
        self.assertTrue((kb / ".git").is_dir())
        self.assertEqual(self.values(), dict(KB_ROOT=str(kb), FEISHU_ENABLED="1", TELEGRAM_ENABLED="0",
                                            FEISHU_APP_ID="cli", FEISHU_APP_SECRET=SECRET,
                                            FEISHU_CHAT_IDS="", INKSTONE_DATA_DIR=""))

    def test_both_and_special_values_round_trip(self):
        value = r"""a = 'b' # C:\test "x" """
        self.assertEqual(self.wizard(str(self.kb), "2", "cli", value, CHAT, TOKEN, "-123", "http://a:b@c",
                                     f'"{self.data}"'), 0)
        config = self.values()
        self.assertEqual(config["FEISHU_APP_SECRET"], value.strip())
        self.assertEqual(config["TOKEN"], TOKEN)
        self.assertEqual(config["INKSTONE_DATA_DIR"], str(self.data))
        self.assertEqual(config["TELEGRAM_ENABLED"] + config["FEISHU_ENABLED"], "11")
        self.assertFalse(self.data.exists())

    def test_telegram_only(self):
        self.assertEqual(self.wizard(str(self.kb), "3", TOKEN, "123", "", ""), 0)
        self.assertEqual(self.values()["FEISHU_ENABLED"], "0")
        self.assertNotIn("FEISHU_APP_SECRET", self.values())

    def test_update_preserves_bom_crlf_comments_unknown_keys_and_credentials(self):
        prefix = b"\xef\xbb\xbf# comment\r\n\r\nOTHER = foo#bar\r\n"
        self.env.write_bytes(prefix + (
            f"KB_ROOT={self.kb}\r\nTOKEN={TOKEN}\r\nCHAT_ID=123\r\nFEISHU_CHAT_IDS={CHAT}\r\n"
            f"FEISHU_APP_ID=cli\r\nFEISHU_APP_SECRET={SECRET}\r\n").encode())
        self.assertEqual(self.wizard("", "", "new", "", "", "", "", "", ""), 0)
        self.assertTrue(self.env.read_bytes().startswith(prefix))
        self.assertEqual(self.values()["FEISHU_APP_ID"], "new")
        self.assertEqual(self.values()["FEISHU_APP_SECRET"], SECRET)
        self.assertEqual(self.values()["TOKEN"], TOKEN)

    def test_cancel(self):
        for error in (EOFError(), KeyboardInterrupt()):
            self.env.write_bytes(b"# untouched")
            self.assertEqual(self.wizard(str(self.kb), "", "cli", error), 1)
            self.assertEqual(self.env.read_bytes(), b"# untouched")
            self.assertIn("已取消初始化，未修改 .env", self.output)

    def test_reject_injection_and_invalid_paths(self):
        for bad in ("x\nTOKEN=bad", "a\rb", "a\x00", "a\u2028b", '"bad', "bad'", "$TOKEN", "%FEISHU_APP_SECRET%"):
            with self.subTest(bad=bad):
                self.assertEqual(self.wizard(str(self.kb), "", "cli", SECRET, "", bad), 1)
                self.assertFalse(self.env.exists())

    def test_replace_failure_cleans_up(self):
        self.env.write_bytes(b"# old")
        with patch("os.replace", side_effect=OSError(SECRET)), patch("os.fsync") as flush:
            self.assertEqual(self.wizard(str(self.kb), "", "cli", SECRET, "", ""), 1)
        flush.assert_called_once()
        self.assertEqual(self.env.read_bytes(), b"# old")
        self.assertEqual(list(self.root.glob(".env.*")), [])

    def test_invalid_kb_and_secret_input(self):
        for kb in ('"broken', "%TOKEN%", "$FEISHU_APP_SECRET"):
            self.assertEqual(self.wizard(kb), 1)
        self.assertEqual(self.wizard(str(self.kb), "", "cli", SECRET + "\nOTHER=value"), 1)
        self.assertFalse(self.env.exists())

    def test_real_prompt_uses_hidden_input(self):
        with patch("builtins.input", side_effect=[str(self.kb), "", "cli", ""]), \
                patch("getpass.getpass", side_effect=[SECRET, CHAT]) as hidden:
            self.assertEqual(setup_cli.initialize(out=self.output.append), 0)
        self.assertEqual(hidden.call_count, 2)
        self.assert_private()


class Doctor(Sandbox):
    def setUp(self):
        super().setUp()
        self.config = dict(KB_ROOT=self.kb, INKSTONE_DATA_DIR=self.data, FEISHU_ENABLED=1,
                           FEISHU_APP_ID="cli", FEISHU_APP_SECRET=SECRET, FEISHU_CHAT_IDS=CHAT,
                           TOKEN=TOKEN, TELEGRAM_ENABLED=0)
        self.write()
        self.session = self.enterContext(patch("feishu._session"))
        self.http = self.session.return_value.__enter__.return_value
        self.spec = self.enterContext(patch("importlib.util.find_spec", return_value=object()))

    def write(self, **changes):
        self.env.write_text("".join(f"{k}={v}\n" for k, v in (self.config | changes).items()), encoding="utf8")

    def check(self, code, *messages, online=False):
        self.output.clear()
        self.assertEqual(doctor.diagnose(not online, self.output.append), code, self.output)
        self.assert_private()
        text = "\n".join(self.output)
        self.assertIn("汇总", text)
        for msg in messages:
            self.assertIn(msg, text)
        if not online:
            self.session.assert_not_called()

    def online(self, code, messages, *responses):
        def response(payload):
            if isinstance(payload, BaseException):
                return payload
            return Mock(status_code=200, json=Mock(return_value=payload))

        self.http.post.side_effect = [response(responses[0])]
        self.http.get.side_effect = [response(x) for x in responses[1:]]
        self.check(code, *messages, online=True)
        for call in self.http.post.call_args_list + self.http.get.call_args_list:
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertLessEqual(call.kwargs["timeout"], 10)

    def test_offline_no_migration_or_creation(self):
        before = self.env.read_bytes()
        legacy = self.root / paths.STATE_NAME
        legacy.write_bytes(b"{}")
        (self.root / "inbox.log").touch()
        files = set(self.root.iterdir())
        self.check(0, "--offline", "旧版 feishu_state.json", "旧版 inbox.log", "尚无 feishu_state.json")
        self.assertEqual(files, set(self.root.iterdir()))
        self.assertEqual(self.env.read_bytes(), before)
        self.assertEqual(legacy.read_bytes(), b"{}")
        self.assertFalse(self.data.exists())
        self.assertNotIn("TOKEN", os.environ)

    def test_missing_env_and_kb(self):
        self.env.unlink()
        self.check(1, "manage.py init")
        self.write(KB_ROOT=self.root / "absent")
        self.check(1, "KB_ROOT")
        self.assertFalse((self.root / "absent").exists())

    def test_channels(self):
        self.write(FEISHU_APP_SECRET="")
        self.check(1, "FEISHU_APP_SECRET", online=True)
        self.session.assert_not_called()
        self.write(FEISHU_ENABLED=0)
        self.check(1, "至少启用")
        self.write(FEISHU_ENABLED=0, TELEGRAM_ENABLED=1)
        self.check(1, "CHAT_ID")

    def test_paths_and_redaction(self):
        for value in ('"broken', "$TOKEN", "%FEISHU_APP_SECRET%"):
            self.write(INKSTONE_DATA_DIR=value)
            self.check(1, "INKSTONE_DATA_DIR")
        self.write(INKSTONE_DATA_DIR=self.data / SECRET / TOKEN / CHAT)
        self.check(0, "***")

    def test_empty_and_bad_whitelist(self):
        self.write(FEISHU_CHAT_IDS="")
        self.check(0, "/chatid")
        for value in ("bad", CHAT + ",", CHAT + ", ,oc_b", ",，"):
            self.write(FEISHU_CHAT_IDS=value)
            self.check(1, "非法 ID")

    def test_state_and_log_tail(self):
        self.data.mkdir()
        state = self.data / paths.STATE_NAME
        log = self.data / "inbox.log"
        state.write_bytes(b"{}")
        log.write_bytes(b"ERROR" + b"x" * 32768)
        self.check(0, "JSON 格式正常", "未见明显报错")
        state.write_bytes(b"[]")
        log.write_text("Traceback " + SECRET + TOKEN + CHAT)
        self.check(1, "损坏", "报错线索")

    def test_video(self):
        self.check(0, "视频可选依赖已安装")
        self.spec.return_value = None
        self.check(0, "uv sync --locked --extra video")

    def test_credentials(self):
        self.online(1, ["App Secret"], DENIED)
        self.http.get.assert_not_called()

    def test_chat_scope(self):
        self.online(1, ["im:chat:readonly", "创建版本 → 发布"], AUTH, DENIED)

    def test_no_groups(self):
        self.online(0, ["拉进专属收集群"], AUTH, page())
        self.http.get.assert_called_once()

    def test_missing_group(self):
        self.online(1, ["不在列表"], AUTH, page("oc_other"), page())
        self.assertEqual(self.http.get.call_args.kwargs["params"]["container_id"], "oc_other")

    def test_pagination_prefers_whitelist(self):
        self.online(0, ["群历史试读成功"], AUTH, page("oc_other", cursor="next"), page(CHAT), page())
        self.assertEqual(self.http.get.call_args_list[1].kwargs["params"]["page_token"], "next")
        self.assertEqual(self.http.get.call_args.kwargs["params"],
                         {"container_id_type": "chat", "container_id": CHAT, "page_size": 1})
        self.http.post.assert_called_once()

    def test_cursor_loop(self):
        self.online(0, ["分页重复"], AUTH, page(cursor="same"), page(cursor="same"))

    def test_history_scope(self):
        self.online(1, ["im:message 和 im:message.group_msg"], AUTH, page(CHAT), DENIED)

    def test_timeout_never_echoes_exception(self):
        self.online(0, ["网络", "--offline"], AUTH, requests.Timeout(SECRET + TOKEN + CHAT + TENANT))

    def test_redirect_rejected(self):
        self.http.post.return_value = Mock(status_code=302)
        self.check(0, "服务响应", online=True)
        self.http.get.assert_not_called()

    def test_windows_process_tree_and_startup(self):
        exe = self.root / ".venv" / "Scripts" / "python.exe"

        def row(pid, parent, cmd):
            return dict(ProcessId=pid, ParentProcessId=parent, CommandLine=cmd)

        processes = [row(1, 0, "uv run inbox.py"), row(2, 1, f'"{exe}" inbox.py'),
                     row(3, 2, f'"{exe}" inbox.py'), row(4, 0, 'python "C:\\other\\inbox.py"')]
        self.probe.return_value = dict(processes=processes, entries=[str(self.root / "start-inbox.vbs")])
        with patch.object(sys, "platform", "win32"):
            self.check(0, "一个收件箱实例", "有本仓库的 start-inbox")
            processes.append(row(5, 0, f'python "{self.root / "inbox.py"}"'))
            self.check(0, "2 个独立实例")
            self.probe.side_effect = OSError(SECRET)
            self.check(0, "无法查询 Windows")

    def test_windows_other_checkout_and_non_windows(self):
        self.probe.return_value = dict(processes=[], entries=[str(self.root) + "-other\\start-inbox.vbs"])
        with patch.object(sys, "platform", "linux"):
            self.check(0, "手动确认")
            self.probe.assert_not_called()
        with patch.object(sys, "platform", "win32"):
            self.check(0, "未识别到", "shell:startup")

    def test_cli_exit(self):
        with patch.object(sys, "argv", ["manage.py", "doctor", "--offline"]), patch("doctor.diagnose", return_value=1) as run:
            with self.assertRaises(SystemExit) as result:
                manage.main()
            run.assert_called_once_with(True)
            self.assertEqual(result.exception.code, 1)
