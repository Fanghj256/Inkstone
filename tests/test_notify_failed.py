"""启动失败提醒只使用临时目录，两个发送接口均离线替换。"""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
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
        self.enterContext(patch.object(feishu, "STATE_FILE", self.state))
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

    def test_only_known_chat(self):
        self.save()
        self.state.write_text('{"oc_only": 123}', encoding="utf-8")
        inbox.notify_failed(self.kb)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[0], "oc_only")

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
