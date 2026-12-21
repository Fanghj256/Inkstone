"""飞书鉴权、消息去重和 Telegram 断线恢复，全部离线。"""

import json
import os
import tempfile
import threading
import unittest
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests

import feishu
import inbox


def response(code=0, status=200, **fields):
    result = requests.Response()
    result.status_code = status
    result.headers["Content-Type"] = "application/json"
    result._content = json.dumps({"code": code, **fields}).encode()
    return result


class FeishuTokenTest(unittest.TestCase):
    def setUp(self):
        self.session = MagicMock()
        self.session.__enter__.return_value = self.session
        self.enterContext(patch.object(feishu, "_session", return_value=self.session))
        self.enterContext(patch.dict(os.environ, FEISHU_APP_ID="id", FEISHU_APP_SECRET="secret"))
        self.enterContext(patch.dict(
            feishu._token, value="old", expires_at=float("inf"), credentials=("id", "secret"), generation=1,
        ))

    def test_concurrent_cold_start(self):
        feishu._token["value"] = ""
        self.session.post.return_value = response(tenant_access_token="new")
        start = threading.Barrier(8, timeout=5)

        def load(_):
            start.wait()
            return feishu.tenant_token()

        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(load, range(8))), ["new"] * 8)
        self.session.post.assert_called_once()

    def test_concurrent_stale_responses_share_refresh(self):
        start = threading.Barrier(8, timeout=5)

        def chats(url, headers, **kwargs):
            if headers["Authorization"] == "Bearer old":
                start.wait()
                return response(99991663)
            self.assertEqual(headers["Authorization"], "Bearer new")
            return response(data={"items": ["ok"]})

        self.session.get.side_effect = chats
        self.session.post.return_value = response(tenant_access_token="new")
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(lambda _: feishu._list_chats(), range(8))), [["ok"]] * 8)
        self.session.post.assert_called_once()
        self.assertEqual(self.session.get.call_count, 16)

    def test_bad_refresh_does_not_replace_cache_or_hold_lock(self):
        before = feishu._token.copy()
        self.session.post.side_effect = [
            requests.Timeout(), response(tenant_access_token=""), response(tenant_access_token="x", expire=-1),
            response(tenant_access_token="new"),
        ]
        for error in (requests.Timeout, RuntimeError, RuntimeError):
            with self.assertRaises(error):
                feishu.tenant_token(force=True)
            self.assertEqual(feishu._token, before)
            self.assertFalse(feishu._token_lock.locked())
        self.assertEqual(feishu.tenant_token(force=True), "new")

    def test_send_retries_each_token_code(self):
        for code in (99991663, 99991665):
            with self.subTest(code=code):
                self.session.post.side_effect = [
                    response(code, status=400), response(tenant_access_token=str(code)), response(),
                ]
                self.assertEqual(feishu.send_text("chat", "text")["code"], 0)
                self.assertEqual(self.session.post.call_args.kwargs["headers"]["Authorization"],
                                 f"Bearer {code}")

    def test_no_replay_for_server_errors_and_other_credentials(self):
        for status, code in [(503, 99991663), (500, 99991665), (400, 99991664),
                             (400, 99991668), (400, 99991661), (400, 99991671)]:
            with self.subTest(status=status, code=code), patch("builtins.print"):
                self.session.post.reset_mock()
                self.session.post.side_effect = [response(code, status=status)]
                self.assertEqual(feishu.send_text("chat", "text")["code"], code)
                self.session.post.assert_called_once()

    def test_auth_redirect_cannot_replace_cache(self):
        before = feishu._token.copy()
        self.session.post.return_value = response(status=302, tenant_access_token="fake")
        with self.assertRaisesRegex(RuntimeError, "302"):
            feishu.tenant_token(force=True)
        self.assertFalse(self.session.post.call_args.kwargs["allow_redirects"])
        self.assertEqual(feishu._token, before)

    def test_cache_tracks_both_credentials(self):
        self.session.post.side_effect = [
            response(tenant_access_token="second"), response(tenant_access_token="third"),
        ]
        self.assertEqual(feishu.tenant_token(), "old")
        os.environ["FEISHU_APP_ID"] = "id2"
        self.assertEqual(feishu.tenant_token(), "second")
        os.environ["FEISHU_APP_SECRET"] = "secret2"
        self.assertEqual(feishu.tenant_token(), "third")
        self.assertEqual(feishu.tenant_token(), "third")
        self.assertEqual(self.session.post.call_count, 2)

    def test_same_token_refresh_is_coalesced_per_generation(self):
        barrier = threading.Barrier(8, timeout=5)
        local = threading.local()

        def chats(url, headers, **kwargs):
            self.assertEqual(headers["Authorization"], "Bearer old")
            if not getattr(local, "retried", False):
                local.retried = True
                barrier.wait()
                return response(99991665, status=400)
            return response(data={"items": ["ok"]})

        self.session.get.side_effect = chats
        self.session.post.return_value = response(tenant_access_token="old")
        for expected in (1, 2):
            with ThreadPoolExecutor(8) as pool:
                self.assertEqual(list(pool.map(lambda _: feishu._list_chats(), range(8))), [["ok"]] * 8)
            self.assertEqual(self.session.post.call_count, expected)

    def test_download_sniffs_errors_without_json_header(self):
        for content_type in (None, "application/octet-stream"):
            with self.subTest(content_type=content_type):
                expired = response(99991663, msg="expired")
                denied = response(99991672, msg="denied")
                image = response()
                image._content = b"\x89PNG\x00\xff"
                for item in (expired, denied, image):
                    item.headers.clear()
                    if content_type:
                        item.headers["Content-Type"] = content_type
                self.session.get.side_effect = [expired, image, denied]
                self.session.post.reset_mock()
                self.session.post.return_value = response(tenant_access_token="new")
                self.assertEqual(feishu.download_resource("mid", "key", "image"), image.content)
                with self.assertRaisesRegex(RuntimeError, "99991672"):
                    feishu.download_resource("mid", "key")
                self.session.post.assert_called_once()

    def test_declared_json_error_is_checked_even_above_sniff_limit(self):
        self.session.get.return_value = response(99991672, msg="x" * 65536)
        with self.assertRaisesRegex(RuntimeError, "99991672"):
            feishu.download_resource("mid", "key")
        self.session.post.assert_not_called()

    def test_download_preserves_non_error_data(self):
        for raw in (b"{not json", b"{\xff", b"plain text", b'{"code": "text"}', b'{"code": false}'):
            item = response()
            item.headers.clear()
            item._content = raw
            self.session.get.return_value = item
            self.assertEqual(feishu.download_resource("mid", "key"), raw)
        self.session.post.assert_not_called()

    def test_send_returns_final_api_error(self):
        self.session.post.side_effect = [
            response(status=401), response(tenant_access_token="new"), response(99991665, status=401),
        ]
        with patch("builtins.print") as log:
            self.assertEqual(feishu.send_text("chat", "text")["code"], 99991665)
        self.assertEqual(self.session.post.call_count, 3)
        log.assert_called_once()

    def test_history_unauthorized_without_json(self):
        unauthorized = response(status=401)
        unauthorized._content = b"unauthorized"
        self.session.get.side_effect = [unauthorized, response(data={"items": ["ok"]})]
        self.session.post.return_value = response(tenant_access_token="new")
        self.assertEqual(feishu._history("chat", 0, 1), ["ok"])
        self.session.post.assert_called_once()
        self.assertEqual(self.session.get.call_count, 2)

    def test_second_failure_and_permissions(self):
        self.session.get.side_effect = [response(99991665), response(99991665)]
        self.session.post.return_value = response(tenant_access_token="new")
        with self.assertRaisesRegex(RuntimeError, "99991665"):
            feishu._history("chat", 0, 1)
        self.session.post.assert_called_once()
        self.session.get.side_effect = [response(99991672), response(230001), response(status=429)]
        for error in (RuntimeError, RuntimeError, requests.HTTPError):
            with self.assertRaises(error):
                feishu._history("chat", 0, 1)
        self.session.post.assert_called_once()

    def test_download_preserves_business_json(self):
        for raw in (
            b'{"code": 42, "city": "Paris"}',
            b'{"code": 99991665, "msg": "expired", "city": "Paris"}',
            b'{"code": 99991665}',
            b'{"code": 42, "msg": 1, "error": "text"}',
            b'{"code": true, "msg": "ok"}',
            b'{"code": 0, "error": {}}',
        ):
            with self.subTest(raw=raw):
                item = response()
                item._content = raw
                self.session.get.return_value = item
                self.assertEqual(feishu.download_resource("mid", "key"), raw)
        self.session.post.assert_not_called()

    def test_download_inline_token_error_retries(self):
        expired = response(99991665, msg="expired")
        expired.headers["Content-Disposition"] = 'inline; filename="attachment.json"'
        self.session.get.side_effect = [expired, response()]
        self.session.post.return_value = response(tenant_access_token="new")
        self.assertEqual(feishu.download_resource("mid", "key"), response().content)
        self.session.post.assert_called_once()
        self.assertEqual(self.session.get.call_count, 2)

    def test_download_bom_without_type_retries_only_token_errors(self):
        expired = response(99991665, msg="expired", data={})
        denied = response(99991672, error={"log_id": "test"})
        for item in (expired, denied):
            item.headers.clear()
            item._content = b"\xef\xbb\xbf \r\n\t" + item.content
        self.session.get.side_effect = [expired, response(), denied]
        self.session.post.return_value = response(tenant_access_token="new")
        self.assertEqual(feishu.download_resource("mid", "key"), response().content)
        with self.assertRaisesRegex(RuntimeError, "99991672"):
            feishu.download_resource("mid", "key")
        self.session.post.assert_called_once()
        self.assertEqual(self.session.get.call_count, 3)

    def test_download_retries_and_preserves_attachment(self):
        attachment = response(99991663, msg="expired")
        attachment.headers["Content-Disposition"] = 'Attachment; filename="sample.json"'
        self.session.get.side_effect = [response(99991665, msg="expired"), attachment]
        self.session.post.return_value = response(tenant_access_token="new")
        self.assertEqual(feishu.download_resource("mid", "key"), attachment.content)
        self.session.post.assert_called_once()
        self.session.get.side_effect = [response(status=401), response(99991665, msg="expired")]
        with self.assertRaisesRegex(RuntimeError, "下载失败"):
            feishu.download_resource("mid", "key", "image")
        self.assertEqual(self.session.get.call_count, 4)

    def test_file_rewound_and_send_retried_separately(self):
        uploads = []
        replies = iter([response(status=401), response(tenant_access_token="new"),
                        response(data={"file_key": "key"}), response(99991663),
                        response(tenant_access_token="next"), response()])

        def post(url, **kwargs):
            if "files" in kwargs:
                uploads.append(kwargs["files"]["file"][1].read())
            return next(replies)

        self.session.post.side_effect = post
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.txt"
            path.write_bytes(b"example")
            self.assertEqual(feishu.send_file("chat", path)["code"], 0)
        self.assertEqual(uploads, [b"example", b"example"])


class FeishuSeenTest(unittest.TestCase):
    def test_fifo_and_concurrent_claim(self):
        with patch.object(feishu, "_seen", OrderedDict()), patch.object(feishu, "_SEEN_LIMIT", 3):
            def complete(mid):
                owner = object()
                if not feishu._claim_message(mid, owner):
                    return False
                feishu._finish_message(mid, owner, True)
                return True

            for mid in "abc":
                self.assertTrue(complete(mid))
            self.assertFalse(complete("a"))
            self.assertTrue(complete("d"))
            self.assertEqual(list(feishu._seen), list("bcd"))
            with ThreadPoolExecutor(8) as pool:
                self.assertEqual(sum(pool.map(complete, ["same"] * 100)), 1)
            self.assertEqual(list(feishu._seen), ["c", "d", "same"])


class TelegramRetryTest(unittest.TestCase):
    def run_poll(self, results, times, auto=False):
        with (
            patch.object(inbox.tg, "api", side_effect=[*results, KeyboardInterrupt()]),
            patch.object(inbox.time, "sleep") as sleep,
            patch.object(inbox.time, "monotonic", side_effect=times),
            patch("builtins.print") as log,
            self.assertRaises(KeyboardInterrupt),
        ):
            inbox._serve(Path("."), auto_proxy=auto)
        return [c.args[0] for c in sleep.call_args_list], "\n".join(c.args[0] for c in log.call_args_list)

    def test_outage_summary_recovery_and_reset(self):
        offline = ConnectionError("proxy down")
        delays, logs = self.run_poll(
            [{}, *([offline] * 8), [], [], offline], [0, 10, 30, 70, 150, 270, 390, 1800, 1810],
        )
        self.assertEqual(delays, [10, 20, 40, 80, 120, 120, 120, 120, 10])
        self.assertEqual(logs.count("暂时连不上"), 2)
        self.assertEqual(logs.count("已恢复连接"), 1)
        self.assertIn("静默重试 6 次", logs)
        self.assertEqual(len(logs.splitlines()), 5)

    def test_auto_proxy_switches_quietly_until_all_ports_fail(self):
        with (
            patch.dict(os.environ, PROXY="http://127.0.0.1:7897"),
            patch.object(inbox, "_proxy_port", side_effect=[10808, None, 7897, None]),
        ):
            delays, logs = self.run_poll([{}, *([ConnectionError()] * 4), []], [0, 10], auto=True)
        self.assertEqual(delays, [10, 20])
        self.assertEqual(len(logs.splitlines()), 3)
        self.assertIn("已恢复连接", logs)

    def test_startup_auth_and_network_change(self):
        auth = RuntimeError("getMe 失败：401")
        delays, logs = self.run_poll([auth, auth, ConnectionError(), {}, []], [0, 5, 15])
        self.assertEqual(delays, [5, 10, 20])
        self.assertEqual(logs.count("TOKEN"), 1)
        self.assertEqual(logs.count("暂时连不上"), 1)
        self.assertEqual(logs.count("已恢复连接"), 1)
