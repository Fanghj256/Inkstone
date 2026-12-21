"""离线验证飞书会话过滤、配置加载和 /chatid。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

import channels
import feishu
import inbox


def message(chat_id, kind, data):
    return SimpleNamespace(chat_id=chat_id, message_id="mid", message_type=kind,
                           content=json.dumps(data))


class FeishuWhitelistTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("FEISHU_CHAT_IDS", None)
        self.enterContext(patch.dict(feishu._seen, clear=True))
        self.enterContext(patch.dict(feishu._inflight, clear=True))
        self.enterContext(patch.object(channels, "_pending", {}))
        self.send = self.enterContext(patch.object(feishu, "send_text"))
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(feishu.runtime_paths, "ROOT", self.kb / "src"))
        self.enterContext(patch.dict(os.environ, INKSTONE_DATA_DIR=str(self.kb)))

    def test_parse_and_reread_environment(self):
        self.assertEqual(feishu._allowed_chat_ids(), set())
        for raw, expected in (
            ("", set()), (" , ，  ,", set()), (" oc_a ", {"oc_a"}),
            ("oc_a,oc_b", {"oc_a", "oc_b"}),
            (" oc_a , oc_b ， ,oc_a， ", {"oc_a", "oc_b"}),
        ):
            with self.subTest(raw=raw):
                os.environ["FEISHU_CHAT_IDS"] = raw
                self.assertEqual(feishu._allowed_chat_ids(), expected)

    def test_inbox_loads_env_before_bot_start(self):
        (self.kb / ".env").write_text(
            f"KB_ROOT={self.kb}\nFEISHU_CHAT_IDS=oc_a， oc_b\n", encoding="utf-8")
        with (
            patch.object(inbox.tg, "ROOT", self.kb),
            patch.object(sys, "argv", ["inbox.py"]),
            patch.object(inbox, "run_bot", side_effect=lambda: self.assertEqual(
                feishu._allowed_chat_ids(), {"oc_a", "oc_b"})) as start,
        ):
            inbox.main()
            start.assert_called_once()

    def test_unrestricted_and_listed_messages_are_saved(self):
        with patch.object(channels.store, "git_commit"):
            for raw, chat in (("", "oc_work"), ("， ", "oc_b"), ("oc_a，oc_b", "oc_a")):
                os.environ["FEISHU_CHAT_IDS"] = raw
                msg = message(chat, "text", {"text": chat})
                with patch.object(feishu.threading, "Thread") as thread:
                    thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"](
                        *thread.call_args.kwargs["args"], **thread.call_args.kwargs["kwargs"])
                    feishu._on_message(self.kb, SimpleNamespace(message=msg))
                feishu._seen.clear()
        self.assertEqual(len(list((self.kb / "001-inbox").glob("*.md"))), 3)

    def test_unlisted_messages_stop_before_dispatch_or_side_effects(self):
        os.environ["FEISHU_CHAT_IDS"] = "oc_a,oc_b"
        channels.set_pending(feishu.FeishuChannel(), "oc_work", "003-notes")
        before = channels._pending.copy()
        with (
            patch.object(feishu.threading, "Thread") as thread,
            patch.object(feishu, "_parse_message") as parse,
            patch.object(feishu, "download_resource") as download,
            patch.object(channels, "handle_text") as handle,
            patch.object(channels.store, "save_file") as save,
            patch("builtins.print") as log,
        ):
            for kind, data in (
                ("text", {"text": "工作消息"}), ("text", {"text": "/video"}),
                ("text", {"text": "@_user_1 /chatid"}),
                ("post", {"title": "https://example.com"}),
                ("interactive", {"url": "https://example.com"}),
                ("image", {"image_key": "img"}), ("file", {"file_key": "file"}),
                ("unknown", {}),
            ):
                with self.subTest(kind=kind, data=data):
                    msg = message("oc_work", kind, data)
                    feishu._on_message(self.kb, SimpleNamespace(message=msg))
                    feishu._dispatch(self.kb, msg)
                    for mock in (thread, parse, download, handle, save, log, self.send):
                        mock.assert_not_called()
                    self.assertEqual(channels._pending, before)
                    self.assertFalse(feishu._seen)

    def test_chatid_only_replies_and_preserves_pending_even_on_failure(self):
        channels.set_pending(feishu.FeishuChannel(), "oc_a", "003-notes")
        before = channels._pending.copy()
        with patch.object(channels, "handle_text") as handle:
            for text in ("/chatid", "  @_user_1 /ChaTID  ", "/CHATID"):
                with self.subTest(text=text):
                    self.send.reset_mock()
                    if text != "/chatid":
                        os.environ["FEISHU_CHAT_IDS"] = "oc_b, oc_a"
                    if text == "/CHATID":
                        self.send.side_effect = OSError("offline")
                    feishu._dispatch(self.kb, message("oc_a", "text", {"text": text}))
                    self.send.assert_called_once_with(
                        "oc_a", "当前会话 ID：oc_a\n"
                        "想让机器人只看这里，把下面这行复制到 .env 里，然后重启机器人。\n"
                        "FEISHU_CHAT_IDS=oc_a")
                    handle.assert_not_called()
                    self.assertEqual(channels._pending, before)

    def test_only_standalone_commands_trigger_chatid(self):
        with patch.object(channels, "handle_text") as handle:
            feishu._dispatch(self.kb, message("oc_a", "interactive", {"title": "/chatid"}))
            feishu._dispatch(self.kb, message("oc_a", "text", {"text": "/chatid 说明"}))
            self.assertEqual(handle.call_count, 2)
            self.send.assert_not_called()

    def test_backfill_targets_explicit_ids_only_and_skips_chatid(self):
        os.environ["FEISHU_CHAT_IDS"] = "oc_dm，oc_group,oc_dm"
        command = {"message_id": "cmd", "msg_type": "text",
                   "body": {"content": json.dumps({"text": "@_user_1 /CHATID"})}}
        link = {"message_id": "url", "msg_type": "text",
                "body": {"content": json.dumps({"text": "https://example.com"})}}
        for item in (command, link):
            item.update(sender={"sender_type": "user"}, create_time="30000")
        with (
            patch.object(feishu.time, "time", return_value=100000),
            patch.object(feishu, "_load_state", return_value={"oc_work": 10, "oc_group": 20, "oc_dm": 15}),
            patch.object(feishu, "_save_state") as save,
            patch.object(feishu, "_list_chats") as chats,
            patch.object(feishu, "_history", side_effect=[[command], [link]]) as history,
            patch.object(channels, "handle_urls") as handle,
        ):
            feishu.backfill(self.kb)
        chats.assert_not_called()
        self.assertEqual(history.call_args_list, [
            call("oc_dm", 15, 100000), call("oc_group", 20, 100000)])
        self.assertEqual(save.call_count, 4)
        save.assert_called_with({"oc_work": 10, "oc_dm": 100000, "oc_group": 100000})
        handle.assert_called_once()
        self.assertEqual(handle.call_args.args[2:], ("oc_group", ["https://example.com"]))
        self.assertEqual(set(feishu._seen), {"url"})
        self.send.assert_not_called()
