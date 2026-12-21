"""启动失败提醒只使用临时目录，两个发送接口均离线替换。"""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import feishu
import inbox
import store


class FailedSummaryTest(unittest.TestCase):
    def setUp(self):
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.kb / "002-references/failed"
        self.state = self.kb / "feishu_state.json"
        self.enterContext(patch.dict(os.environ, clear=True, FEISHU_APP_ID="id",
                                     FEISHU_APP_SECRET="secret"))
        self.enterContext(patch.object(feishu.runtime_paths, "ROOT", self.kb / "src"))
        self.enterContext(patch.dict(os.environ, INKSTONE_DATA_DIR=str(self.kb)))
        self.enterContext(patch.dict(feishu._seen, clear=True))
        self.enterContext(patch.dict(feishu._inflight, clear=True))
        self.send = self.enterContext(patch.object(feishu, "send_text"))
        self.tg = self.enterContext(patch.object(inbox.tg, "send"))
        self.chats = self.enterContext(patch.object(feishu, "_list_chats"))
        self.log = self.enterContext(patch("builtins.print"))
        self.addCleanup(self.chats.assert_not_called)

    def save(self):
        store.save_failure(self.kb, "https://example.com/a", "网页打不开")

    def test_whitelist_dynamic_and_isolated(self):
        self.save()
        self.state.write_text('{"oc_work": 99}', encoding="utf-8")
        os.environ["FEISHU_CHAT_IDS"] = "oc_b， oc_a, oc_b oc_c"
        self.send.side_effect = [RuntimeError("不可达"), None, None, None]
        inbox.notify_failed(self.kb)
        self.assertIn("不可达", str(self.log.call_args))
        os.environ["FEISHU_CHAT_IDS"] = "oc_d"
        inbox.notify_failed(self.kb)
        self.assertEqual([c.args[0] for c in self.send.call_args_list],
                         ["oc_a", "oc_b", "oc_c", "oc_d"])
        self.tg.assert_not_called()

    def live(self, chat_id, sender="user"):
        msg = SimpleNamespace(chat_id=chat_id, message_id=f"{sender}-{chat_id}",
                              message_type="text", content='{"text":"你好"}')
        event = SimpleNamespace(message=msg, sender=SimpleNamespace(sender_type=sender))
        with patch.object(feishu.threading, "Thread") as thread, patch.object(feishu, "_handle"):
            feishu._on_message(self.kb, event)
            if thread.called:
                kwargs = thread.call_args.kwargs
                kwargs["target"](*kwargs["args"], **kwargs["kwargs"])

    def test_empty_group_across_restarts(self):
        self.save()
        with (
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "oc_work"}]),
            patch.object(feishu, "_history", return_value=[]),
        ):
            feishu.backfill(self.kb)
        self.assertIsInstance(feishu._load_state()["oc_work"], int)
        inbox.notify_failed(self.kb)
        self.send.assert_not_called()
        self.assertIn("FEISHU_CHAT_IDS", str(self.log.call_args))

    def test_real_user_only_and_multiple_chats(self):
        self.save()
        self.state.write_text('{"oc_work": 123}', encoding="utf-8")
        for sender in ("app", None):
            self.live("oc_work", sender)
        self.live("bad id")
        inbox.notify_failed(self.kb)
        self.send.assert_not_called()

        self.live("oc_only")
        with (
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "oc_work"}]),
            patch.object(feishu, "_history", return_value=[]) as history,
        ):
            feishu.backfill(self.kb)
        history.assert_called_once()
        self.assertEqual(history.call_args.args[:2], ("oc_work", 123))
        inbox.notify_failed(self.kb)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], "oc_only")
        self.live("oc_other")
        inbox.notify_failed(self.kb)
        self.send.assert_called_once()
        self.assertIn("多个互动会话", str(self.log.call_args))
        self.assertIn("FEISHU_CHAT_IDS", str(self.log.call_args))

    def test_live_during_backfill_preserved(self):
        feishu._save_state({"oc_work": 123})

        def receive(*args):
            self.live("oc_dm")
            return []

        with (
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "oc_work"}]),
            patch.object(feishu, "_history", side_effect=receive),
        ):
            feishu.backfill(self.kb)
        self.assertEqual(feishu.summary_targets(), ["oc_dm"])
        self.assertIn("oc_work", feishu._load_state())

    def test_invalid_ids_never_expand_targets(self):
        self.save()
        invalid = ["bad id", "oc_", "oc_a b", "oc_x/", "", None, 12]
        feishu._save_state({"bad id": 123, feishu._CONFIRMED: invalid})
        inbox.notify_failed(self.kb)
        self.live("oc_dm")
        os.environ["FEISHU_CHAT_IDS"] = "bad id,oc_,oc_x/"
        inbox.notify_failed(self.kb)
        feishu.backfill(self.kb)
        self.assertFalse(feishu._chat_allowed("oc_dm"))
        self.send.assert_not_called()
        os.environ["FEISHU_CHAT_IDS"] += "，oc_valid,oc_valid"
        inbox.notify_failed(self.kb)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], "oc_valid")

    def test_incomplete_credentials_exit_or_run_telegram(self):
        self.save()
        for missing in ("FEISHU_APP_ID", "FEISHU_APP_SECRET"):
            with (
                self.subTest(missing=missing),
                patch.dict(os.environ, {missing: " ", "FEISHU_CHAT_IDS": "oc_a"}),
                patch.object(inbox, "kb_root", return_value=self.kb),
                patch.object(inbox.threading, "Thread") as thread,
                patch.object(inbox, "_serve", side_effect=KeyboardInterrupt) as serve,
                patch.object(inbox.time, "sleep", side_effect=AssertionError("空转")),
            ):
                self.log.reset_mock()
                self.assertFalse(inbox._feishu_enabled())
                with self.assertRaisesRegex(SystemExit, "没有可启动的通道"):
                    inbox._run_bot()
                self.assertIn(missing, str(self.log.call_args_list))
                self.assertNotIn("通道已启用", str(self.log.call_args_list))
                os.environ.update(TOKEN="token", PROXY="http://localhost")
                with self.assertRaises(KeyboardInterrupt):
                    inbox._run_bot()
                serve.assert_called_once_with(self.kb)
                self.assertNotIn(feishu.start, [c.kwargs["target"] for c in thread.call_args_list])
                self.tg.reset_mock()
                inbox.notify_failed(self.kb)
                self.tg.assert_called_once()
                self.send.assert_not_called()

    def test_unknown_or_ambiguous(self):
        self.save()
        for state in (None, {}, [], {"a": 1, "b": 2}, {"a": "bad"}):
            with self.subTest(state=state):
                if state is not None:
                    self.state.write_text(json.dumps(state), encoding="utf-8")
                self.log.reset_mock()
                inbox.notify_failed(self.kb)
                self.assertIn("跳过失败提醒", str(self.log.call_args))
                self.send.assert_not_called()

    def test_first_poll_cannot_add_target(self):
        self.save()
        self.state.write_text('{"oc_work": 123}', encoding="utf-8")
        with patch.object(inbox.time, "sleep"):
            inbox._delayed_summary(self.kb, {})
        self.send.assert_not_called()

    def test_telegram_only(self):
        self.save()
        del os.environ["FEISHU_APP_ID"]
        os.environ["TOKEN"] = "token"
        inbox.notify_failed(self.kb)
        self.tg.assert_called_once()
        self.send.assert_not_called()

    def test_both_channels_and_errors(self):
        self.save()
        os.environ.update(TOKEN="token", FEISHU_CHAT_IDS="oc_a")
        for sender in (None, self.tg, self.send):
            with self.subTest(sender=sender):
                self.tg.reset_mock(side_effect=True)
                self.send.reset_mock(side_effect=True)
                self.log.reset_mock()
                if sender:
                    sender.side_effect = RuntimeError("发送异常")
                inbox.notify_failed(self.kb)
                self.tg.assert_called_once()
                self.send.assert_called_once_with("oc_a", self.tg.call_args.args[0])
                if sender:
                    self.assertIn("发送异常", str(self.log.call_args))

    def test_slow_telegram_does_not_delay_feishu(self):
        self.save()
        os.environ.update(TOKEN="token", FEISHU_CHAT_IDS="oc_a")
        sent = threading.Event()
        self.send.side_effect = lambda *_: sent.set()
        waits = []
        self.tg.side_effect = lambda _: waits.append(sent.wait(2))
        inbox.notify_failed(self.kb)
        self.assertEqual(waits, [True])

    def test_missing_empty_and_disabled(self):
        os.environ.update(TOKEN="token", FEISHU_CHAT_IDS="oc_a")
        inbox.notify_failed(self.kb)
        self.folder.mkdir(parents=True)
        inbox.notify_failed(self.kb)
        self.save()
        os.environ.update(TELEGRAM_ENABLED="0", FEISHU_ENABLED="0")
        inbox.notify_failed(self.kb)
        self.tg.assert_not_called()
        self.send.assert_not_called()

    def test_mixed_records(self):
        self.save()
        store.save_failure(self.kb, "https://example.com/b", "超时")
        os.environ["FEISHU_CHAT_IDS"] = "oc_a"
        for name, data in [("bad.json", b"\xff"), ("empty.json", b"{}"),
                           ("list.json", b"[]"), ("broken.json", b"{")]:
            (self.folder / name).write_bytes(data)
        inbox.notify_failed(self.kb)
        text = self.send.call_args.args[1]
        for part in ("6 条", "https://example.com/a", "网页打不开", "https://example.com/b",
                     "超时", "bad.json", "empty.json", "list.json", "broken.json",
                     "原链接", "删掉", "002-references/failed/"):
            self.assertIn(part, text)

    def test_long_summary(self):
        os.environ["FEISHU_CHAT_IDS"] = "oc_a"
        for i in range(15):
            store.save_failure(self.kb, f"https://example.com/{i}/" + "x" * 500, "慢" * 500)
        inbox.notify_failed(self.kb)
        self.send.assert_called_once()
        text = self.send.call_args.args[1]
        self.assertIn("15 条", text)
        self.assertEqual(text.count("· "), 10)
        self.assertIn("其余 5 条", text)
        self.assertNotIn("慢" * 101, text)
        self.assertIn("删掉", text)
        self.assertLessEqual(len(text), 3000)
