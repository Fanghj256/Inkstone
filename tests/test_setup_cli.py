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
        for secret in (SECRET, TOKEN, CHAT, TENANT, "secretpass", "secret%70ass", "proxyuser"):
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

    def test_proxy_parts_hidden_in_prompts_and_path_errors(self):
        proxy = "http://proxyuser:secret%70ass@127.0.0.1:10808"
        self.env.write_text(f"KB_ROOT={self.kb}\nPROXY={proxy}\nINKSTONE_DATA_DIR=secretpass/proxyuser\n")
        self.assertEqual(self.wizard("", "3", TOKEN, "123", "", ""), 0)
        os.environ["HTTPS_PROXY"] = proxy
        with self.assertRaises(OSError) as error:
            with paths.safe_path_errors():
                raise OSError("proxyuser/secretpass/secret%70ass")
        self.assertEqual(str(error.exception), "***/***/***")

    def test_case_variants_merge_in_place_and_load_new_value(self):
        self.env.write_text(f"kb_root={self.kb}\ntoken=old1\n# retain\nToKeN=old2\nchat_id=123\n")
        self.assertEqual(self.wizard("", "", TOKEN, "", "", ""), 0)
        text = self.env.read_text()
        self.assertIn(f"# retain\nTOKEN={TOKEN}\nchat_id=123", text)
        self.assertNotIn("old", text)
        self.assertEqual(text.upper().count("TOKEN="), 1)
        tg.load_env(self.env)
        self.assertEqual(os.environ["TOKEN"], TOKEN)
        self.assertEqual(os.environ["CHAT_ID"], "123")
        self.assertEqual(tg.parse_env("token=old\nTOKEN=new"), {"TOKEN": "new"})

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

    def test_proxy_parts_hidden_in_data_directory(self):
        self.write(PROXY="http://proxyuser:secretpass@127.0.0.1:10808",
                   INKSTONE_DATA_DIR=self.data / "proxyuser" / "secretpass")
        self.check(0, "***")

    def test_proxy_password_path_separators_and_repr(self):
        proxy = "http://user:test%2Fpassword@localhost"
        self.write(PROXY=proxy, INKSTONE_DATA_DIR="test/password")
        self.check(0, "***")
        self.assertNotIn("password", "\n".join(self.output))
        for encoded in ("test%2Fpassword", "test%5Cpassword"):
            os.environ["PROXY"] = proxy.replace("test%2Fpassword", encoded)
            for form in (encoded, "test/password", r"test\password", r"test\\password"):
                with self.subTest(encoded=encoded, form=form):
                    self.assertEqual(paths.display(form), "***")
            with self.assertRaises(OSError) as error:
                with paths.safe_path_errors():
                    raise OSError(2, "missing", r"C:\test\password")
            self.assertNotIn("password", str(error.exception))

    def test_proxy_password_collapsed_paths(self):
        for encoded, raw in (("test%2F.%2Fpassword", "test/./password"),
                             ("test%2F%2Fpassword", "test//password")):
            proxy = f"http://user:{encoded}@localhost"
            with self.subTest(encoded=encoded, source="doctor"):
                self.write(PROXY=proxy, INKSTONE_DATA_DIR=raw)
                self.check(0, "***")
                self.assertNotIn("password", "\n".join(self.output))
            with self.subTest(encoded=encoded, source="errors"), patch.dict(os.environ, PROXY=proxy):
                with self.assertRaises(OSError) as error:
                    with paths.safe_path_errors():
                        raise OSError(2, "missing", r"C:\test\password")
                self.assertNotIn("password", str(error.exception))
                for form in (raw, "test/password", r"test\password", r"test\\password"):
                    self.assertEqual(paths.display(form), "***")

    def test_ignored_path_fragments_do_not_mask_punctuation(self):
        path = r"C:\folder/subdir\file.txt"
        self.assertEqual(paths.display(path, ("", ".", "/", "\\", "//", "./", "x/..")), path)

    def test_collapsed_single_segment_only_matches_at_boundaries(self):
        for encoded, segment in (("e", "e"), ("-", "-"), ("%23", "#"), ("file", "file")):
            proxy = f"http://user:x%2F..%2F{encoded}@localhost"
            with self.subTest(segment=segment), patch.dict(os.environ, PROXY=proxy):
                ordinary = "folder/test-file#example"
                self.assertEqual(paths.display(ordinary), ordinary)
                self.assertEqual(paths.display("folder/test-file"), "folder/test-file")
                self.assertEqual(paths.display(f"{segment}/dir\\{segment}"), r"***/dir\***")
                self.assertEqual(paths.display(f"'{segment}' {segment} \"{segment}\""), "'***' *** \"***\"")
                self.assertEqual(paths.display(f"prefix-x/../{segment}-suffix"), "prefix-***-suffix")
                self.assertEqual(paths.display(f"prefix-x%2F..%2F{encoded}-suffix"), "prefix-***-suffix")
                self.assertEqual(paths.display(f"a{segment}b", (segment,)), "a***b")
        self.assertEqual(paths.display("a/../b", ("x/../..",)), "a/../b")

    def test_implicit_single_channel(self):
        base = f"KB_ROOT={self.kb}\nINKSTONE_DATA_DIR={self.data}\n"
        for channel in ("FEISHU_APP_ID=cli\nFEISHU_APP_SECRET=" + SECRET, "TOKEN=" + TOKEN + "\nCHAT_ID=123"):
            self.env.write_text(base + channel)
            self.check(0, "需处理 0 项")
        self.env.write_text(base + f"FEISHU_APP_ID=cli\nFEISHU_APP_SECRET={SECRET}\nCHAT_ID=123")
        self.check(0, "需处理 0 项")
        self.env.write_text(base)
        self.check(1, "至少启用")
        self.env.write_text(base + "FEISHU_APP_ID=cli")
        self.check(1, "FEISHU_APP_SECRET")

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
        self.write(FEISHU_CHAT_IDS="")
        self.online(0, ["拉进专属收集群"], AUTH, page())
        self.http.get.assert_called_once()

    def test_no_groups_with_whitelist(self):
        self.online(1, ["白名单群不在列表", "拉机器人入群"], AUTH, page())
        self.http.get.assert_called_once()

    def test_other_business_errors_are_not_scope_errors(self):
        self.online(1, ["业务码 12345"], AUTH, {"code": 12345, "msg": SECRET})
        self.assertNotIn("im:chat:readonly", "\n".join(self.output))
        self.online(1, ["机器人未入群"], AUTH, page(CHAT), {"code": 230002, "msg": "bot not in chat " + CHAT})
        self.assertNotIn("im:message.group_msg", "\n".join(self.output))
        self.online(0, ["过于频繁"], AUTH, {"code": 123, "msg": "rate limit " + SECRET})

    def test_known_permission_codes_and_scope_message(self):
        for error in ({"code": 99991679}, {"code": 111, "msg": "missing scope " + SECRET}):
            self.online(1, ["im:chat:readonly"], AUTH, error)

    def test_http_permission_and_transient_failures(self):
        self.http.post.return_value = Mock(status_code=200, json=Mock(return_value=AUTH))
        for status in (403, 429, 502):
            self.http.get.return_value = Mock(status_code=status)
            if status == 403:
                self.check(1, "im:chat:readonly", online=True)
            else:
                self.check(0, f"HTTP {status}", online=True)
                self.assertNotIn("im:chat:readonly", "\n".join(self.output))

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

    def test_python_option_operands_are_not_scripts(self):
        script = f'"{self.root / "inbox.py"}"'

        def count(args):
            return win.instances(self.root, [dict(ProcessId=2, ParentProcessId=1, CommandLine="python " + args)])

        for option in ("-W", "-X", "-Q", "--check-hash-based-pycs", "-m", "-c"):
            self.assertEqual(count(f"{option} {script} unrelated.py"), 0)
        self.assertEqual(count(f"-W ignore -X utf8 -- {script}"), 1)
        self.assertEqual(count(f"-m unrelated {script}"), 0)

    def test_python_short_option_clusters(self):
        script = f'"{self.root / "inbox.py"}"'

        def count(args):
            return win.instances(self.root, [dict(ProcessId=2, ParentProcessId=1, CommandLine="python " + args)])

        for option in ("-IW", "-uX", "-IQ", "-Ic", "-Im", "-Icmodule", "-Immodule"):
            with self.subTest(option=option):
                self.assertEqual(count(f"{option} {script} unrelated.py"), 0)
        for options in ("-IW ignore", "-uX utf8", "-IWignore", "-uXdev", "-Iu --"):
            with self.subTest(options=options):
                self.assertEqual(count(f"{options} {script}"), 1)
        self.assertEqual(win._python_script(["--", "-Im"]), "-Im")

    def test_startup_requires_real_target(self):
        root = r"C:\my project"
        other = r"C:\elsewhere\start-inbox.vbs"
        for target in ("start-inbox.bat", "start-inbox.vbs", "inbox.py"):
            self.assertTrue(win._startup_target(root, dict(target=root + "\\" + target, cwd="C:\\other")))
        self.assertFalse(win._startup_target(root, dict(target=other, cwd=root)))
        self.assertFalse(win._startup_target(root, dict(target="wscript.exe", args=other, cwd=root)))
        self.assertTrue(win._startup_target(root, dict(target="wscript.exe", args="start-inbox.vbs", cwd=root)))
        self.assertFalse(win._startup_target(root, f'echo "{root}\\start-inbox.bat"'))
        self.assertTrue(win._startup_target(root, f'@call "{root}\\start-inbox.bat"'))
