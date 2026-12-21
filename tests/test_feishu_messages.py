"""飞书收信和补收共用的消息样例，不连接飞书或抓取网页。"""

import json
import os
import tempfile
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
        self.enterContext(patch.dict(os.environ, FEISHU_CHAT_IDS=""))
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(feishu.runtime_paths, "ROOT", self.kb / "src"))
        self.enterContext(patch.dict(os.environ, INKSTONE_DATA_DIR=str(self.kb)))
        self.send = self.enterContext(patch.object(feishu, "send_text"))
        self.enterContext(patch.dict(feishu._seen, clear=True))
        self.enterContext(patch.dict(feishu._inflight, clear=True))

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

    def test_encoded_share_uses_only_display_fields_and_target(self):
        for field, label, link in (("content", "title", "url"), ("card", "text", "href")):
            with self.subTest(field=field):
                share = {label: "分享", link: ARTICLE, "config": {"url": VIDEO},
                         "metadata": {"text": "隐藏", "url": "https://ignore.example"}}
                msg = message("interactive", {field: json.dumps(share)})
                self.assertEqual(feishu._message_text("interactive", msg.content), f"分享\n{ARTICLE}")
                with patch.object(channels, "handle_urls") as handle:
                    feishu._dispatch(self.kb, msg)
                self.assertEqual(handle.call_args.args[3], [ARTICLE])

    def test_structured_url_preserves_trailing_punctuation(self):
        url = "https://example.com/search?q=abc!"
        for msg in (
            message("post", {"content": [[{"tag": "a", "text": "搜索", "href": url}]]}),
            message("interactive", {"url": url}),
            message("interactive", {"text": f"{url}.", "url": url}),
            message("interactive", {"multi_url": {"pc_url": url}}),
            message("interactive", {"card_link": {"default_url": url}}),
            message("interactive", {"text": f"[搜索]({url})"}),
        ):
            with self.subTest(msg=msg):
                text = feishu._message_text(msg.message_type, msg.content)
                self.assertEqual(channels.URL_RE.findall(text), [url])

    def test_inline_chinese_suffix_uses_exact_button_url(self):
        for url in ("https://example.com/a", "https://example.com/a中文?q=abc!"):
            with self.subTest(url=url):
                card = {"elements": [{"tag": "markdown", "content": f"{url}推荐"},
                                     {"tag": "button", "url": url}]}
                text = feishu._message_text("interactive", json.dumps(card))
                self.assertIn("推荐", text)
                self.assertEqual(channels.URL_RE.findall(text), [url])

    def test_titled_markdown_images_do_not_enter_queue(self):
        for quote in ("'", '"'):
            with self.subTest(quote=quote), patch.object(channels, "handle_urls") as handle:
                image = f"![封面](https://cdn.example/a {quote}photo title{quote})"
                msg = message("interactive", {"text": f"{image} [阅读]({ARTICLE})"})
                self.assertEqual(feishu._message_text("interactive", msg.content), f"封面 阅读 {ARTICLE}")
                feishu._dispatch(self.kb, msg)
                self.assertEqual(handle.call_args.args[3], [ARTICLE])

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
        for kind in ("image", "file", "media", "audio", "video"):
            msg = message(kind, {"text": "附件", "url": VIDEO})
            with self.subTest(kind=kind), patch.object(feishu, "_handle_file") as handle:
                feishu._dispatch(self.kb, msg)
                handle.assert_called_once_with(self.kb, "chat", msg, live=None)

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

    def test_post_node_boundaries_markdown_and_truncated_labels(self):
        msg = message("post", {"content": [[
            {"tag": "text", "text": VIDEO}, {"tag": "text", "text": "后续文字"},
            {"tag": "md", "text": f"**{VIDEO}**。"},
            {"tag": "a", "text": "  https://b23.tv/abc... ", "href": VIDEO},
            {"tag": "md", "text": f"[https://mp.weixin.qq.com/s/abc...]({ARTICLE})"},
            {"tag": "a", "href": ARTICLE},
        ]]})
        text = feishu._message_text("post", msg.content)
        self.assertIn("后续文字", text)
        self.assertEqual(channels.URL_RE.findall(text), [VIDEO, ARTICLE])

    def test_legacy_card_named_links_and_extra(self):
        card = {"elements": [
            {"tag": "markdown", "content": "阅读", "href": {"urlVal": {"url": ARTICLE}}},
            {"tag": "div", "extra": {"tag": "button", "url": VIDEO}},
        ]}
        text = feishu._message_text("interactive", json.dumps(card))
        self.assertEqual(text, f"阅读\n{ARTICLE}\n{VIDEO}")

    def test_platform_link_priority(self):
        fields = ["url", "default_url", "pc_url", "android_url", "ios_url"]
        for index, field in enumerate(fields):
            with self.subTest(field=field):
                links = {key: "https://example.com/" + key if i >= index else "app://skip"
                         for i, key in enumerate(fields)}
                card = {"body": {"elements": [{"multi_url": links}]}}
                self.assertEqual(feishu._message_text("interactive", json.dumps(card)), links[field])
        card = {"card_link": {"default_url": ARTICLE, "pc_url": VIDEO}}
        self.assertEqual(feishu._message_text("interactive", json.dumps(card)), ARTICLE)

    def test_markdown_image_is_not_fetched(self):
        msg = message("interactive", {"elements": [
            {"tag": "markdown", "content": f"![封面](https://cdn.example/p.jpg) [原文]({ARTICLE})"},
        ]})
        self.assertIn("封面", feishu._message_text("interactive", msg.content))
        with patch.object(channels, "handle_urls") as handle:
            feishu._dispatch(self.kb, msg)
        self.assertEqual(handle.call_args.args[3], [ARTICLE])

    def test_display_strings_are_not_json_wrappers(self):
        literal = '{"elements":[{"text":"原样保留"}]}'
        data = {"title": "[123]", "elements": [{"tag": "plain_text", "content": literal}]}
        self.assertEqual(feishu._message_text("interactive", json.dumps(data)), f"[123]\n{literal}")

    def test_explicit_learn_with_mention_uses_href(self):
        msg = message("post", {"content": [[
            {"tag": "at", "user_id": "bot", "user_name": "机器人"},
            {"tag": "text", "text": "/learn "}, {"tag": "a", "text": "watch", "href": VIDEO},
        ]]})
        with patch.object(channels.video, "note_draft", side_effect=LookupError) as draft:
            feishu._dispatch(self.kb, msg)
        draft.assert_called_once_with(self.kb, VIDEO, "")

    def test_display_content_cannot_trigger_commands(self):
        with (
            patch.object(channels, "set_pending") as pending,
            patch.object(channels, "learn") as learn,
            patch.object(channels, "save_text") as save,
            patch.object(channels, "handle_urls") as urls,
        ):
            for title in ("/video", "/note 内容", "/learn watch"):
                feishu._dispatch(self.kb, message("interactive", {"header": {"title": title}}))
                self.assertEqual(save.call_args.args[1:3], (title, "001-inbox"))
            for msg in (
                message("interactive", {"title": "/video", "url": ARTICLE}),
                message("post", {"content": [[{"tag": "a", "text": "/video", "href": ARTICLE}]]}),
            ):
                feishu._dispatch(self.kb, msg)
                self.assertFalse(urls.call_args.kwargs["force_video"])
            pending.assert_not_called()
            learn.assert_not_called()

    def test_reply_failure_does_not_escape_dispatch(self):
        self.send.side_effect = OSError("offline")
        for kind in ("post", "interactive"):
            feishu._dispatch(self.kb, message(kind, {}))
        self.assertEqual(self.send.call_count, 2)

    def test_live_and_backfill_share_dedup_in_either_order(self):
        msg = message("interactive", {"href": {"urlVal": {"url": ARTICLE}},
                                      "multi_url": {"pc_url": VIDEO}})
        event = SimpleNamespace(message=msg)
        history = [{"sender": {"sender_type": "user"}, "create_time": "2000",
                    "message_id": msg.message_id, "msg_type": msg.message_type,
                    "body": {"content": msg.content}}]
        with (
            patch.object(feishu, "_load_state", side_effect=lambda: {"chat": 1}),
            patch.object(feishu, "_save_state"),
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "chat"}]),
            patch.object(feishu, "_history", return_value=history),
            patch.object(feishu.threading, "Thread") as thread,
            patch.object(channels, "handle_urls") as handle,
        ):
            thread.return_value.start.side_effect = lambda: thread.call_args.kwargs["target"](
                *thread.call_args.kwargs["args"], **thread.call_args.kwargs["kwargs"])
            for live_first in (True, False):
                with self.subTest(live_first=live_first):
                    feishu._seen.clear()
                    handle.reset_mock()
                    if live_first:
                        feishu._on_message(self.kb, event)
                    feishu.backfill(self.kb)
                    if not live_first:
                        feishu._on_message(self.kb, event)
                    handle.assert_called_once()
                    self.assertEqual(handle.call_args.args[3], [ARTICLE, VIDEO])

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

    def test_backfill_links_notes_and_dedup(self):
        messages = [
            {"message_id": "bad", "msg_type": "interactive", "body": {"content": "{"}},
            {"message_id": "note", "msg_type": "post", "body": {"content": '{"title":"note"}'}},
            {"message_id": "mid", "msg_type": "interactive", "body": {"content": json.dumps({"url": VIDEO})}},
            {"message_id": "post", "msg_type": "post", "body": {"content": json.dumps({"title": ARTICLE})}},
        ]
        for item in messages:
            item.update(sender={"sender_type": "user"}, create_time="2000")
        with (
            patch.object(feishu, "_load_state", side_effect=lambda: {"chat": 1}),
            patch.object(feishu, "_save_state"),
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "chat"}]),
            patch.object(feishu, "_history", return_value=messages * 2),
            patch.object(channels, "save_text") as note,
            patch.object(channels, "handle_urls") as handle,
        ):
            feishu.backfill(self.kb)
        self.assertEqual([call.args[3] for call in handle.call_args_list], [[VIDEO], [ARTICLE]])
        note.assert_called_once()
        self.assertEqual(note.call_args.args[1], "note")
        self.assertEqual(set(feishu._seen), {"mid", "post", "note"})
