"""飞书收信和补收共用的消息样例，不连接飞书或抓取网页。"""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import channels
import feishu


VIDEO = "https://www.bilibili.com/video/BV12345678/?p=2"
ARTICLE = "https://mp.weixin.qq.com/s?__biz=abc&mid=123"


def message(kind, data):
    return SimpleNamespace(message_id="mid", chat_id="chat", message_type=kind,
                           content=json.dumps(data))


class FeishuMessageTest(unittest.TestCase):
    def setUp(self):
        self.kb = Path(".")
        self.send = self.enterContext(patch.object(feishu, "send_text"))
        self.enterContext(patch.object(feishu, "_seen", set()))

    def test_post_locales_and_paragraphs(self):
        post = {"title": "标题", "content": [
            [{"tag": "text", "text": "第一"}, {"tag": "text", "text": "段"}],
            [{"tag": "img", "image_key": "img"}, {"tag": "text", "text": "第二段"}],
        ]}
        for data in (post, {"en_us": post}, {"en_us": {"title": "Other"}, "zh_cn": post}):
            with self.subTest(data=data):
                self.assertEqual(feishu._message_text("post", json.dumps(data)), "标题\n第一段\n第二段")

    def test_post_mixed_links_and_images(self):
        msg = message("post", {"zh_cn": {"content": [[
            {"tag": "a", "text": "视频", "href": VIDEO},
            {"tag": "text", "text": "和"},
            {"tag": "a", "text": ARTICLE, "href": ARTICLE},
            {"tag": "img", "image_key": "img"},
            {"tag": "a", "href": VIDEO},
        ]]}})
        text = feishu._message_text("post", msg.content)
        self.assertIn("视频", text)
        self.assertEqual(channels.URL_RE.findall(text), [VIDEO, ARTICLE])
        with patch.object(channels, "handle_urls") as handle:
            feishu._dispatch(self.kb, msg)
        self.assertEqual(handle.call_args.args[3], [VIDEO, ARTICLE])
        self.send.assert_not_called()

    def test_card_nested_markdown_and_buttons(self):
        card = {
            "header": {"title": {"tag": "plain_text", "content": "分享"}},
            "body": {"elements": [
                {"tag": "markdown", "content": f"[原文]({ARTICLE})"},
                {"columns": [{"elements": [
                    {"text": {"tag": "lark_md", "content": "相关视频"}, "href": VIDEO},
                ]}]},
                {"actions": [{"multi_url": {"url": VIDEO}, "value": {"text": "隐藏参数"}}]},
            ]},
            "config": {"url": "https://ignore.example"},
        }
        text = feishu._message_text("interactive", json.dumps(card))
        self.assertEqual(text, f"分享\n原文 {ARTICLE}\n相关视频\n{VIDEO}")

    def test_share_card_link(self):
        data = {"title": "阅读", "url": ARTICLE, "image_key": "img"}
        self.assertEqual(feishu._message_text("share", json.dumps(data)), f"阅读\n{ARTICLE}")

    def test_encoded_card_ignores_metadata(self):
        nested = {"elements": [{"text": "正文"}], "config": {"url": VIDEO}}
        data = {"content": json.dumps(nested), "title": "\ud800"}
        self.assertEqual(feishu._message_text("interactive", json.dumps(data)), "正文")

    def test_malformed_attachment(self):
        msg = message("file", {"file_key": ["bad"]})
        with patch.object(feishu, "download_resource") as download:
            feishu._dispatch(self.kb, msg)
            download.assert_not_called()
        self.assertIn("重新发送", self.send.call_args.args[1])

    def test_card_note_and_text_command(self):
        for msg, body, folder in (
            (message("interactive", {"elements": [[{"text": "随手记"}]]}), "随手记", "001-inbox"),
            (message("text", {"text": "@_user_1 /note 备忘"}), "备忘", "003-notes"),
        ):
            with self.subTest(msg=msg), patch.object(channels, "save_text") as save:
                feishu._dispatch(self.kb, msg)
                save.assert_called_once_with(self.kb, body, folder, kind=folder, channel="feishu")

    def test_media_routing(self):
        for kind in ("image", "file", "media", "audio"):
            msg = message(kind, {"text": "附件", "url": VIDEO})
            with self.subTest(kind=kind), patch.object(feishu, "_handle_file") as handle:
                feishu._dispatch(self.kb, msg)
                handle.assert_called_once_with(self.kb, "chat", msg)

    def test_malformed_or_empty(self):
        with patch.object(feishu, "_handle") as handle:
            for raw in (None, "{", "[]", "null", "{}", "[" * 2000, '{"elements":[null,1]}'):
                for kind in ("text", "post", "interactive", "unknown"):
                    msg = message(kind, {})
                    msg.content = raw
                    self.send.reset_mock()
                    feishu._dispatch(self.kb, msg)
                    if kind != "text":
                        self.assertIn("链接", self.send.call_args.args[1])
            handle.assert_not_called()

    def test_image_only_post(self):
        msg = message("post", {"content": [[{"tag": "img", "image_key": "k"}]]})
        feishu._dispatch(self.kb, msg)
        self.assertIn("直接发图片", self.send.call_args.args[1])

    def test_ignore_bot_missing_event_and_duplicates(self):
        event = SimpleNamespace(message=message("text", {"text": "你好"}),
                                sender=SimpleNamespace(sender_type="app"))
        with patch.object(feishu.threading, "Thread") as thread:
            feishu._on_message(self.kb, None)
            feishu._on_message(self.kb, event)
            thread.assert_not_called()
            event.sender.sender_type = "user"
            feishu._on_message(self.kb, event)
            feishu._on_message(self.kb, event)
            thread.return_value.start.assert_called_once()

    def test_backfill_links_only_and_dedup(self):
        messages = [
            {"message_id": "bad", "msg_type": "interactive", "body": {"content": "{"}},
            {"message_id": "note", "msg_type": "post", "body": {"content": '{"title":"note"}'}},
            {"message_id": "mid", "msg_type": "interactive", "body": {"content": json.dumps({"url": VIDEO})}},
            {"message_id": "post", "msg_type": "post", "body": {"content": json.dumps({"title": ARTICLE})}},
        ]
        with (
            patch.object(feishu, "_load_state", return_value={}),
            patch.object(feishu, "_save_state"),
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "chat"}]),
            patch.object(feishu, "_history", return_value=messages * 2),
            patch.object(channels, "handle_urls") as handle,
        ):
            feishu.backfill(self.kb)
        self.assertEqual([call.args[3] for call in handle.call_args_list], [[VIDEO], [ARTICLE]])
        self.assertEqual(feishu._seen, {"mid", "post"})
