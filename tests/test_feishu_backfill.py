"""离线验证飞书历史补收与断点恢复。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import requests

import channels
import feishu
import store

ORIGINAL_DOWNLOAD = feishu.download_resource


def msg(mid, ms=12001, kind="text", **content):
    return {"message_id": mid, "create_time": str(ms), "msg_type": kind,
            "sender": {"sender_type": "user"},
            "body": {"content": json.dumps(content or {"text": mid})}}


class BackfillTest(unittest.TestCase):
    def setUp(self):
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, FEISHU_CHAT_IDS="oc_a"))
        self.enterContext(patch.dict(feishu._seen, clear=True))
        self.enterContext(patch.dict(feishu._inflight, clear=True))
        self.enterContext(patch.dict(channels._pending, clear=True))
        self.enterContext(patch.object(feishu.runtime_paths, "ROOT", self.kb / "src"))
        self.enterContext(patch.dict(os.environ, INKSTONE_DATA_DIR=str(self.kb)))
        self.now = self.enterContext(patch.object(feishu.time, "time", return_value=20))
        self.send = self.enterContext(patch.object(feishu, "send_text"))
        self.download = self.enterContext(patch.object(feishu, "download_resource", return_value=b"data"))
        self.enterContext(patch.object(store, "git_commit"))
        feishu._save_state({"oc_a": 10})

    def recover(self, items):
        with patch.object(feishu, "_history", return_value=items):
            feishu.backfill(self.kb)
        return feishu._load_state()

    def test_notes_files_and_card_isolation(self):
        state = self.recover([
            msg("idea"), msg("note", text="/note hello"), msg("prefix", text="/note"),
            msg("pic", kind="image", image_key="img"),
            msg("doc", kind="file", file_key="key", file_name="info.txt"),
            msg("card", kind="interactive", title="/note display"),
        ])
        self.assertEqual(state, {"oc_a": 20})
        self.assertEqual(self.download.call_args_list,
                         [call("pic", "img", "image"), call("doc", "key", "file")])
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"data")
        self.assertEqual((self.kb / "002-references/files/info.txt").read_bytes(), b"data")
        inbox = [p.read_text(encoding="utf-8") for p in (self.kb / "001-inbox").glob("*.md")]
        self.assertEqual(len(inbox), 2)
        self.assertTrue(any("/note display" in body for body in inbox))
        note, = (self.kb / "003-notes").glob("*.md")
        self.assertIn("hello", note.read_text(encoding="utf-8"))

    def test_skip_without_receipts(self):
        items = [msg("bot") | {"sender": {"sender_type": "app"}},
                 msg("unknown") | {"sender": {}}, msg("gone") | {"deleted": True},
                 msg("cmd", text="/CHATID"), msg("empty", kind="interactive", elements=[]),
                 msg("img", kind="post", content=[[{"tag": "img"}]])]
        items.extend(msg(kind, kind=kind) for kind in ("audio", "media", "video", "sticker", "file"))
        self.assertEqual(self.recover(items), {"oc_a": 20})
        self.send.assert_not_called()
        self.download.assert_not_called()
        self.assertFalse(list(self.kb.rglob("*.md")))

    def test_retry_same_millisecond_after_restart_and_other_chat(self):
        os.environ["FEISHU_CHAT_IDS"] = "oc_a,oc_b"
        feishu._save_state({"oc_a": 10, "oc_b": 10})
        items = [msg("first"), msg("pic", kind="image", image_key="key"), msg("last", 13000)]
        self.download.side_effect = [requests.Timeout(), b"ok"]
        with patch.object(feishu, "_history", side_effect=[items, [msg("other")], items]) as history:
            feishu.backfill(self.kb)
            self.assertEqual(set(feishu._seen), {"first", "other"})
            self.assertEqual(feishu._load_state(), {"oc_a": 12, "oc_b": 20,
                                                    "_backfill_ms": {"oc_a": 1},
                                                    "_backfill_ids": {"oc_a": ["first"]}})
            feishu._seen.clear()
            feishu.backfill(self.kb)
            history.assert_called_with("oc_a", 12, 20)
        self.assertEqual(feishu._load_state(), {"oc_a": 20, "oc_b": 20})
        self.assertEqual(len(list(self.kb.rglob("*.md"))), 3)
        self.assertEqual((self.kb / "002-references/files/pic.jpg").read_bytes(), b"ok")

    def test_handler_error_retries_in_process(self):
        items = [msg("ok"), msg("retry", 14000), msg("later", 15000)]
        with patch.object(channels, "handle_text", side_effect=[None, OSError(), None, None]) as handle:
            self.assertEqual(self.recover(items)["oc_a"], 12)
            self.assertEqual(list(feishu._seen), ["ok"])
            self.assertEqual(self.recover(items), {"oc_a": 20})
            self.assertEqual([c.args[3] for c in handle.call_args_list], ["ok", "retry", "retry", "later"])

    def test_failed_record_must_be_saved_but_receipt_can_fail(self):
        items = [msg("url", text="https://example.org/404")]
        with patch.object(channels.extract, "fetch", side_effect=RuntimeError("404")) as fetch:
            with patch.object(store, "save_failure", side_effect=OSError()):
                self.assertEqual(self.recover(items), {"oc_a": 10})
                self.assertNotIn("url", feishu._seen)
            self.send.side_effect = requests.Timeout()
            self.assertEqual(self.recover(items), {"oc_a": 20})
            record, = (self.kb / "002-references/failed").glob("*.json")
            self.assertEqual(json.loads(record.read_text(encoding="utf-8"))["error"], "404")
            feishu._seen.clear()
            self.now.return_value = 21
            self.assertEqual(self.recover(items), {"oc_a": 21})
            self.assertEqual(fetch.call_count, 2)

    def test_first_scan_only_initializes_allowed_chat(self):
        os.environ["FEISHU_CHAT_IDS"] = "oc_new"
        with patch.object(feishu, "_history") as history:
            feishu.backfill(self.kb)
            history.assert_not_called()
        self.assertEqual(feishu._load_state(), {"oc_a": 10, "oc_new": 20})

    def test_sort_across_pages_and_defer_current_second(self):
        pages = [{"items": [msg("late", 14001), msg("boundary", 20000)],
                  "has_more": True, "page_token": "next"},
                 {"items": [msg("early", 11001), msg("middle", 14000)]}]
        with (patch.object(feishu, "_api", side_effect=[{"code": 0, "data": p} for p in pages]) as api,
              patch.object(channels, "handle_text") as handle):
            feishu.backfill(self.kb)
        self.assertEqual(api.call_args.kwargs["params"]["page_token"], "next")
        self.assertEqual([c.args[3] for c in handle.call_args_list], ["early", "middle", "late"])
        self.now.return_value = 21
        self.assertEqual(self.recover([msg("boundary", 20000)]), {"oc_a": 21})
        self.assertIn("boundary", feishu._seen)

    def test_history_failure_on_second_page_keeps_checkpoint(self):
        pages = [{"code": 0, "data": {"items": [msg("one")], "has_more": True,
                                      "page_token": "next"}}, requests.Timeout()]
        with patch.object(feishu, "_api", side_effect=pages):
            feishu.backfill(self.kb)
        self.assertEqual(feishu._load_state(), {"oc_a": 10})
        self.assertFalse(feishu._seen)
        self.send.assert_not_called()

    def test_merge_concurrent_cursor_and_confirmed_chat(self):
        def during_history(*args):
            feishu._save_state({"oc_a": 10, "oc_else": 18, feishu._CONFIRMED: ["oc_live"],
                                "_backfill_ids": {"oc_else": ["done"]}})
            return [msg("idea")]

        with patch.object(feishu, "_history", side_effect=during_history):
            feishu.backfill(self.kb)
        self.assertEqual(feishu._load_state(), {
            "oc_a": 20, "oc_else": 18, feishu._CONFIRMED: ["oc_live"],
            "_backfill_ids": {"oc_else": ["done"]},
        })

    def test_poll_waits_for_live_owner_then_retries_timeout(self):
        from types import SimpleNamespace

        item = msg("pic", kind="image", image_key="key")
        live = SimpleNamespace(message_id="pic", chat_id="oc_a", message_type="image",
                               content=item["body"]["content"])
        event = SimpleNamespace(message=live, sender=SimpleNamespace(sender_type="user"))
        observed = []

        def timeout(*args):
            owner = feishu._inflight["pic"]
            feishu._finish_message("pic", object(), True)
            observed.append((self.recover([item]), feishu._inflight.get("pic") is owner))
            raise requests.Timeout()

        self.download.side_effect = timeout
        with patch.object(feishu.threading, "Thread") as thread:
            feishu._on_message(self.kb, event)
            job = thread.call_args.kwargs
            job["target"](*job["args"], **job["kwargs"])
        self.assertEqual(observed, [({"oc_a": 10}, True)])
        self.assertFalse(feishu._inflight)
        self.assertNotIn("pic", feishu._seen)
        self.download.side_effect = None
        self.assertEqual(self.recover([item]), {"oc_a": 20})
        feishu._finish_message("pic", job["kwargs"]["owner"], False)
        self.assertIn("pic", feishu._seen)
        self.assertEqual(self.download.call_count, 2)
        self.assertTrue((self.kb / "002-references/files/pic.jpg").exists())

    def test_history_pending_is_private_and_survives_retry(self):
        live = feishu.FeishuChannel()
        channels.set_pending(live, "oc_a", "001-inbox")
        self.recover([msg("video", text="/video")])
        self.assertEqual(channels.take_pending(live, "oc_a"), "001-inbox")
        self.now.return_value = 25
        items = [msg("note", 21000, text="/note"), msg("pic", 22000, "image", image_key="key")]
        self.download.side_effect = [requests.Timeout(), b"ok"]
        state = self.recover(items)
        self.assertEqual(state["_backfill_pending"]["oc_a"]["folder"], "003-notes")
        self.assertEqual(state["oc_a"], 21)
        feishu._seen.clear()
        channels._pending.clear()
        self.assertEqual(self.recover(items), {"oc_a": 25})
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"ok")
        self.assertFalse(channels._pending)

    def test_invalid_keys_and_permanent_download_errors_do_not_block(self):
        items = [msg(str(i), kind="file", file_key=k)
                 for i, k in enumerate(["  ", "", "../bad", 42, "x/y", "a?b"])]
        items += [msg(str(status), kind="image", image_key="img_key")
                  for status in (400, 403, 404, 410, 200)]
        items.append(msg("next"))
        responses = [self.response(status) for status in (400, 403, 404, 410)]
        responses.append(self.response(200, 234003))
        with (patch.object(feishu, "download_resource", ORIGINAL_DOWNLOAD),
              patch.object(feishu, "_token_snapshot", return_value=("token", 1)),
              patch.object(feishu, "_session") as session, patch("builtins.print") as log):
            session.return_value.get.side_effect = responses
            self.assertEqual(self.recover(items), {"oc_a": 20})
            self.assertEqual(session.return_value.get.call_count, 5)
            self.assertIn("附件标识", str(log.call_args_list))
            self.assertIn("404", str(log.call_args_list))
        self.assertIn("next", feishu._seen)
        self.assertEqual(len(list(self.kb.rglob("*.md"))), 1)

    @staticmethod
    def response(status, code=0):
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps({"code": code, "msg": "error"}).encode() if code else b"ok"
        return response

    def test_transient_resource_responses_keep_checkpoint(self):
        items = [msg("doc", kind="file", file_key="key"), msg("later")]
        with (patch.object(feishu, "download_resource", ORIGINAL_DOWNLOAD),
              patch.object(feishu, "_token_snapshot", return_value=("token", 1)),
              patch.object(feishu, "_session") as session):
            session.return_value.get.side_effect = [
                self.response(503), self.response(429), self.response(400, 234019),
                self.response(401), requests.ConnectionError(), self.response(200),
            ]
            for _ in range(4):
                self.assertEqual(self.recover(items), {"oc_a": 10})
                self.assertFalse(feishu._seen)
                self.assertFalse(feishu._inflight)
            self.assertEqual(self.recover(items), {"oc_a": 20})
        self.assertEqual(list(feishu._seen), ["doc", "later"])

    def test_first_scan_keeps_millisecond_lower_bound(self):
        feishu._save_state({})
        self.now.return_value = 20.9
        self.assertEqual(self.recover([]), {"oc_a": 20, "_backfill_ms": {"oc_a": 900}})
        self.now.return_value = 22
        self.assertEqual(self.recover([msg("old", 20100), msg("new", 20950),
                                       msg("next", 21000)]), {"oc_a": 22})
        self.assertEqual(list(feishu._seen), ["new", "next"])

    def test_crash_during_second_message_keeps_first_checkpoint(self):
        items = [msg("first"), msg("second", kind="image", image_key="key")]
        self.download.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.recover(items)
        self.assertEqual(feishu._load_state(), {"oc_a": 12, "_backfill_ms": {"oc_a": 1},
                                              "_backfill_ids": {"oc_a": ["first"]}})
        feishu._seen.clear()
        self.download.side_effect = None
        self.assertEqual(self.recover(items), {"oc_a": 20})
        self.assertEqual(len(list(self.kb.rglob("*.md"))), 1)
        self.assertTrue((self.kb / "002-references/files/second.jpg").exists())

    def test_new_explicit_route_clears_old_pending(self):
        self.recover([msg("prefix", text="/video"), msg("note", text="/note hello"),
                      msg("file", kind="file", file_key="key")])
        self.assertTrue((self.kb / "002-references/files/file.bin").exists())
        self.assertNotIn("_backfill_pending", feishu._load_state())

    def test_live_text_error_does_not_mark_done(self):
        from types import SimpleNamespace

        item = msg("text")
        live = SimpleNamespace(message_id="text", chat_id="oc_a", message_type="text",
                               content=item["body"]["content"])
        owner = object()
        self.assertTrue(feishu._claim_message("text", owner))
        with patch.object(channels, "handle_text", side_effect=OSError()):
            feishu._run_live(self.kb, live, owner=owner, from_user=True)
        self.assertFalse(feishu._seen)
        self.assertFalse(feishu._inflight)
        self.recover([item])
        self.assertIn("text", feishu._seen)
        self.assertEqual(len(list(self.kb.rglob("*.md"))), 1)

    def live(self, item):
        from types import SimpleNamespace

        live = SimpleNamespace(message_id=item["message_id"], chat_id="oc_a", create_time=item["create_time"],
                               message_type=item["msg_type"], content=item["body"]["content"])
        owner = object()
        self.assertTrue(feishu._claim_message(live.message_id, owner))
        feishu._run_live(self.kb, live, owner=owner, from_user=True)

    def test_live_note_then_timed_out_image_recovered_in_notes(self):
        prefix = msg("prefix", text="/note")
        image = msg("pic", 13000, "image", image_key="key")
        self.download.side_effect = [requests.Timeout(), b"ok"]
        self.live(prefix)
        self.live(image)
        self.assertTrue(channels._pending)
        self.assertNotIn("pic", feishu._seen)
        self.recover([prefix, image])
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"ok")
        self.assertFalse(channels._pending)
        self.assertNotIn("_backfill_pending", feishu._load_state())

    def test_recovery_does_not_clear_newer_live_command(self):
        prefix = msg("prefix", text="/note")
        self.live(prefix)
        self.live(msg("newer", 19000, text="/note"))
        self.recover([prefix, msg("pic", 13000, "image", image_key="key")])
        self.assertEqual(channels.take_pending(feishu.FeishuChannel(), "oc_a"), "003-notes")

    def test_live_image_consumes_historical_route_during_replay(self):
        self.recover([msg("prefix", text="/note")])
        self.now.return_value = 25
        image = msg("pic", 21000, "image", image_key="key")
        self.live(image)
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"data")
        self.assertNotIn("_backfill_pending", feishu._load_state())
        later = msg("later", 22000, "image", image_key="other")
        self.live(later)
        self.recover([image, later])
        self.assertEqual(self.download.call_count, 2)
        self.assertTrue((self.kb / "002-references/files/later.jpg").exists())
        self.assertNotIn("_backfill_pending", feishu._load_state())

    def test_note_checkpoint_failure_replays_route_in_same_process(self):
        items = [msg("prefix", text="/note"), msg("pic", 13000, "image", image_key="key")]
        with patch.object(feishu, "_save_state", side_effect=OSError("disk full")):
            self.assertEqual(self.recover(items), {"oc_a": 10})
        self.assertIn("prefix", feishu._seen)
        self.download.assert_not_called()
        self.send.reset_mock()
        with patch.object(feishu, "_save_state", wraps=feishu._save_state) as save:
            self.assertEqual(self.recover(items), {"oc_a": 20})
        checkpoint = save.call_args_list[0].args[0]
        self.assertEqual(checkpoint["_backfill_pending"]["oc_a"]["folder"], "003-notes")
        self.assertEqual(checkpoint["_backfill_ids"]["oc_a"], ["prefix"])
        self.assertTrue((self.kb / "003-notes/pic.jpg").exists())
        self.send.assert_called_once()

    def test_boundary_ids_outlive_memory_eviction(self):
        items = [msg("one"), msg("two"), msg("three"), msg("pic", kind="image", image_key="key")]
        self.download.side_effect = [requests.Timeout(), b"ok"]
        with patch.object(feishu, "_SEEN_LIMIT", 2):
            state = self.recover(items)
            self.assertEqual(list(feishu._seen), ["two", "three"])
            self.assertEqual(state["_backfill_ids"]["oc_a"], ["one", "two", "three"])
            feishu._seen.clear()
            self.assertEqual(self.recover(items), {"oc_a": 20})
        self.assertEqual(len(list(self.kb.rglob("*.md"))), 3)
        self.assertTrue((self.kb / "002-references/files/pic.jpg").exists())

    def test_history_video_silent_and_live_video_still_interactive(self):
        self.assertEqual(self.recover([msg("historical", text="/video")]), {"oc_a": 20})
        self.send.assert_not_called()
        self.assertFalse(channels._pending)
        self.live(msg("fresh", 21000, text="/video"))
        self.send.assert_called_once()
        self.assertEqual(channels.take_pending(feishu.FeishuChannel(), "oc_a"),
                         channels.ROUTES["/video"])

    def test_live_timeout_reserves_route_before_later_live_image(self):
        prefix = msg("prefix", text="/note")
        image = msg("pic", 13000, "image", image_key="key")
        later = msg("later", 14000, "image", image_key="other")
        self.download.side_effect = [requests.Timeout(), b"later", b"pic"]
        self.live(prefix)
        self.live(image)
        route = feishu._load_state()["_live_pending"]["oc_a"]
        self.assertEqual((route["command_id"], route["bound_msg_id"]), ("prefix", "pic"))
        self.live(later)
        self.assertEqual((self.kb / "002-references/files/later.jpg").read_bytes(), b"later")
        self.recover([prefix, image, later])
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"pic")
        self.assertEqual(self.download.call_count, 3)
        self.assertFalse(channels._pending)
        for key in ("_live_pending", "_backfill_pending"):
            self.assertNotIn(key, feishu._load_state())

    def test_history_download_reserves_route_while_live_image_arrives(self):
        def download(mid, *args):
            if mid == "pic":
                self.live(msg("later", 14000, "image", image_key="other"))
            return mid.encode()

        self.download.side_effect = download
        self.recover([msg("prefix", text="/note"), msg("pic", 13000, "image", image_key="key")])
        self.assertEqual((self.kb / "002-references/files/later.jpg").read_bytes(), b"later")
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"pic")
        self.assertNotIn("_backfill_pending", feishu._load_state())

    def test_new_command_preserves_previous_bound_message_across_restart(self):
        prefix = msg("prefix", text="/note")
        image = msg("pic", 13000, "image", image_key="key")
        newer = msg("newer", 14000, text="/idea")
        self.download.side_effect = [requests.Timeout(), b"ok"]
        self.live(prefix)
        self.live(image)
        self.live(newer)
        feishu._seen.clear()
        channels._pending.clear()
        self.recover([prefix, image, newer])
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"ok")
        self.assertNotIn("_route_reservations", feishu._load_state())
        self.assertEqual(feishu._load_state()["_backfill_pending"]["oc_a"]["command_id"], "newer")

    def test_permanent_error_releases_history_binding_for_live_message(self):
        self.recover([msg("prefix", text="/note")])
        self.download.side_effect = [feishu._UnavailableResource("404"), b"ok"]
        self.live(msg("gone", 21000, "image", image_key="key"))
        self.assertNotIn("_backfill_pending", feishu._load_state())
        self.live(msg("later", 22000, "image", image_key="other"))
        self.assertTrue((self.kb / "002-references/files/later.jpg").exists())

    def test_history_route_is_reserved_during_live_timeout_across_restart(self):
        self.recover([msg("prefix", text="/note")])
        image = msg("pic", 21000, "image", image_key="key")
        self.download.side_effect = [requests.Timeout(), b"later", b"pic"]
        self.live(image)
        feishu._seen.clear()
        channels._pending.clear()
        later = msg("later", 22000, "image", image_key="other")
        self.live(later)
        self.now.return_value = 25
        self.recover([image, later])
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"pic")
        self.assertEqual((self.kb / "002-references/files/later.jpg").read_bytes(), b"later")
        self.assertNotIn("_backfill_pending", feishu._load_state())

    def test_split_window_never_revives_replaced_live_command(self):
        old = msg("old", 12001, text="/note")
        new = msg("new", 13500, text="/idea")
        self.live(old)
        self.live(new)
        self.now.return_value = 13.8
        self.recover([old])
        first = msg("first", 14000, "image", image_key="one")
        second = msg("second", 15000, "image", image_key="two")
        self.live(first)
        self.live(second)
        self.assertTrue((self.kb / "001-inbox/first.jpg").exists())
        self.assertTrue((self.kb / "002-references/files/second.jpg").exists())
        self.assertFalse((self.kb / "003-notes/second.jpg").exists())
        self.now.return_value = 16
        self.recover([new, first, second])
        self.assertNotIn("_backfill_pending", feishu._load_state())

    def test_overridden_command_still_routes_earlier_history_after_restart(self):
        old = msg("old", 12001, text="/note")
        new = msg("new", 13500, text="/idea")
        self.live(old)
        self.live(new)
        self.live(msg("first", 14000, "image", image_key="one"))
        feishu._seen.clear()
        self.now.return_value = 13.8
        self.recover([old, msg("missed", 12500, "image", image_key="missed")])
        self.assertTrue((self.kb / "003-notes/missed.jpg").exists())
        self.live(msg("later", 15000, "image", image_key="two"))
        self.assertTrue((self.kb / "002-references/files/later.jpg").exists())

    def test_live_success_ahead_of_failed_pic_survives_restart(self):
        prefix = msg("prefix", 12001, text="/note")
        pic = msg("pic", 13000, "image", image_key="one")
        later = msg("later", 14000, "image", image_key="two")
        self.download.side_effect = [requests.Timeout(), b"later", b"pic"]
        for item in (prefix, pic, later):
            self.live(item)
        done = feishu._load_state()["_live_done"]["oc_a"]
        self.assertEqual(done["later"]["ms"], 14000)
        self.assertNotIn("pic", done)
        feishu._seen.clear()
        channels._pending.clear()
        state = self.recover([prefix, pic, later])
        self.assertEqual(state["oc_a"], 20)
        self.assertNotIn("_live_done", state)
        self.assertNotIn("_boundary_live", state)
        self.assertEqual(self.download.call_count, 3)
        self.assertEqual((self.kb / "003-notes/pic.jpg").read_bytes(), b"pic")
        self.assertEqual((self.kb / "002-references/files/later.jpg").read_bytes(), b"later")
        self.assertEqual(len(list(self.kb.rglob("later*.jpg"))), 1)

    def test_live_success_at_checkpoint_boundary_survives_retry(self):
        later = msg("later", 13000, "image", image_key="two")
        self.live(later)
        self.download.side_effect = [requests.Timeout(), b"pic"]
        items = [msg("first", 13000), msg("pic", 13000, "image", image_key="one"), later]
        state = self.recover(items)
        self.assertNotIn("_live_done", state)
        self.assertIn("later", state["_boundary_live"]["oc_a"])
        feishu._seen.clear()
        state = self.recover(items)
        self.assertNotIn("_boundary_live", state)
        self.assertEqual(state["oc_a"], 20)
        self.assertEqual(self.download.call_count, 3)

    def test_prune_missing_reservation_only_after_full_window_and_release(self):
        prefix = msg("prefix", 12001, text="/note")
        pic = msg("pic", 13000, "image", image_key="one")
        new = msg("new", 13500, text="/idea")
        self.download.side_effect = requests.Timeout()
        for item in (prefix, pic, new):
            self.live(item)
        self.now.return_value = 13.8
        state = self.recover([prefix])
        self.assertEqual(state["_route_reservations"]["oc_a"]["pic"]["create_time_ms"], 13000)
        self.now.return_value = 15
        owner = object()
        self.assertTrue(feishu._claim_message("pic", owner))
        try:
            self.assertIn("_route_reservations", self.recover([new]))
        finally:
            feishu._finish_message("pic", owner, False)
        self.now.return_value = 16
        state = self.recover([])
        self.assertNotIn("_route_reservations", state)
        self.assertEqual(state["_backfill_pending"]["oc_a"]["command_id"], "new")

    def test_missing_reservation_pruned_on_first_complete_scan(self):
        self.download.side_effect = requests.Timeout()
        prefix = msg("prefix", 12001, text="/note")
        new = msg("new", 13500, text="/idea")
        self.live(prefix)
        self.live(msg("pic", 13000, "image", image_key="one"))
        self.live(new)
        self.assertIn("pic", feishu._load_state()["_route_reservations"]["oc_a"])
        state = self.recover([prefix, new])
        self.assertEqual(state["oc_a"], 20)
        self.assertNotIn("_route_reservations", state)
        self.assertNotIn("_live_done", state)

    def test_legacy_reservation_waits_for_its_expiry(self):
        legacy = {"bound_msg_id": "gone", "folder": "003-notes", "until": 21000}
        feishu._save_state({"oc_a": 10, "_route_reservations": {"oc_a": {"gone": legacy}}})
        self.assertIn("_route_reservations", self.recover([]))
        self.now.return_value = 22
        self.assertEqual(self.recover([]), {"oc_a": 22})

    def test_missing_pic_after_note_handoff_and_consumed_new_command(self):
        prefix = msg("prefix", 12001, text="/note")
        self.live(prefix)
        self.now.return_value = 13
        self.assertEqual(self.recover([prefix])["_backfill_pending"]["oc_a"]["command_id"], "prefix")
        self.download.side_effect = [requests.Timeout(), b"later"]
        self.live(msg("pic", 13000, "image", image_key="one"))
        new = msg("new", 13500, text="/idea")
        later = msg("later", 14000, "image", image_key="two")
        self.live(new)
        self.live(later)
        self.assertEqual((self.kb / "001-inbox/later.jpg").read_bytes(), b"later")
        self.assertEqual(feishu._load_state()["_backfill_pending"]["oc_a"]["bound_msg_id"], "pic")
        self.now.return_value = 20
        state = self.recover([new, later])
        self.assertEqual(state["oc_a"], 20)
        for key in ("_backfill_pending", "_live_pending", "_route_reservations"):
            self.assertNotIn(key, state)
        self.assertFalse(channels._pending)

    def test_missing_live_binding_waits_for_window_and_owner_then_clears_cache(self):
        self.live(msg("prefix", 12001, text="/note"))
        self.download.side_effect = requests.Timeout()
        self.live(msg("pic", 13000, "image", image_key="one"))
        self.now.return_value = 13
        self.assertIn("_live_pending", self.recover([]))
        owner = object()
        self.assertTrue(feishu._claim_message("pic", owner))
        try:
            self.now.return_value = 14
            self.assertIn("_live_pending", self.recover([]))
            self.assertTrue(channels._pending)
        finally:
            feishu._finish_message("pic", owner, False)
        self.now.return_value = 15
        self.assertNotIn("_live_pending", self.recover([]))
        self.assertFalse(channels._pending)

    def test_pruning_old_history_binding_preserves_new_live_cache(self):
        prefix = msg("prefix", 12001, text="/note")
        self.live(prefix)
        self.now.return_value = 13
        self.recover([prefix])
        self.download.side_effect = requests.Timeout()
        self.live(msg("pic", 13000, "image", image_key="one"))
        self.live(msg("new", 14500, text="/idea"))
        self.now.return_value = 14.8
        state = self.recover([])
        self.assertNotIn("_backfill_pending", state)
        self.assertEqual(state["_live_pending"]["oc_a"]["command_id"], "new")
        self.assertEqual(channels.take_pending(feishu.FeishuChannel(), "oc_a"), "001-inbox")
