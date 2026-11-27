"""Telegram 自动代理重连回归测试：全部使用 mock，不联网、不读 .env。"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import inbox  # noqa: E402


class _Stop(BaseException):
    """从无限循环里脱身，不走 _serve 的 ConnectionError/RuntimeError 分支。"""


class TelegramProxyTest(unittest.TestCase):
    env = {
        "PROXY": "http://127.0.0.1:7897",
        "HTTP_PROXY": "http://127.0.0.1:7897",
        "HTTPS_PROXY": "http://127.0.0.1:7897",
    }

    def test_auto_proxy_switches_port_and_keeps_offset(self):
        updates = [
            {"username": "test-bot"},
            [{"update_id": 41}],
            ConnectionError("old proxy port closed"),
            _Stop(),
        ]
        with patch.dict(os.environ, self.env, clear=False):
            with (
                patch.object(inbox.tg, "api", side_effect=updates) as api,
                patch.object(inbox, "handle_message") as handle,
                patch.object(inbox, "_proxy_port", return_value=10808) as probe,
                patch.object(inbox.time, "sleep") as sleep,
            ):
                with self.assertRaises(_Stop):
                    inbox._serve(Path("."), auto_proxy=True)

            probe.assert_called_once_with(exclude=frozenset({7897}))
            self.assertEqual(os.environ["PROXY"], "http://127.0.0.1:10808")
            self.assertEqual(os.environ["HTTP_PROXY"], "http://127.0.0.1:10808")
            self.assertEqual(os.environ["HTTPS_PROXY"], "http://127.0.0.1:10808")
            sleep.assert_not_called()
            handle.assert_not_called()

            get_updates = [call for call in api.call_args_list if call.args[0] == "getUpdates"]
            self.assertEqual([call.kwargs["offset"] for call in get_updates], [0, 42, 42])

    def test_auto_proxy_without_new_port_uses_existing_backoff(self):
        updates = [
            {"username": "test-bot"},
            ConnectionError("proxy is down"),
            _Stop(),
        ]
        with patch.dict(os.environ, self.env, clear=False):
            with (
                patch.object(inbox.tg, "api", side_effect=updates),
                patch.object(inbox, "handle_message"),
                patch.object(inbox, "_proxy_port", return_value=None) as probe,
                patch.object(inbox.time, "sleep") as sleep,
            ):
                with self.assertRaises(_Stop):
                    inbox._serve(Path("."), auto_proxy=True)

            probe.assert_called_once_with(exclude=frozenset({7897}))
            sleep.assert_called_once_with(10)
            self.assertEqual(os.environ["PROXY"], "http://127.0.0.1:7897")

    def test_explicit_proxy_never_probes_or_switches(self):
        updates = [
            {"username": "test-bot"},
            ConnectionError("proxy is down"),
            _Stop(),
        ]
        with patch.dict(os.environ, self.env, clear=False):
            with (
                patch.object(inbox.tg, "api", side_effect=updates),
                patch.object(inbox, "handle_message"),
                patch.object(inbox, "_proxy_port") as probe,
                patch.object(inbox.time, "sleep") as sleep,
            ):
                with self.assertRaises(_Stop):
                    inbox._serve(Path("."))

            probe.assert_not_called()
            sleep.assert_called_once_with(10)
            self.assertEqual(os.environ["PROXY"], "http://127.0.0.1:7897")

    def test_auto_proxy_can_switch_during_startup(self):
        with (
            patch.dict(os.environ, self.env),
            patch.object(inbox.tg, "api", side_effect=[
                ConnectionError("startup proxy failed"), {"username": "test-bot"}, _Stop(),
            ]) as api,
            patch.object(inbox, "_proxy_port", return_value=10808),
        ):
            with self.assertRaises(_Stop):
                inbox._serve(Path("."), auto_proxy=True)
            self.assertEqual(os.environ["PROXY"], "http://127.0.0.1:10808")

        self.assertEqual([call.args[0] for call in api.call_args_list], ["getMe", "getMe", "getUpdates"])

    def test_auto_proxy_backs_off_when_both_open_ports_fail(self):
        def connect(address, timeout):
            if address[1] in {7897, 10808}:
                return MagicMock()
            raise OSError("port closed")

        with (
            patch.dict(os.environ, self.env),
            patch.object(inbox.tg, "api", side_effect=[
                {"username": "test-bot"}, ConnectionError("first proxy failed"),
                ConnectionError("second proxy failed"), _Stop(),
            ]),
            patch.object(inbox.socket, "create_connection", side_effect=connect) as connect_mock,
            patch.object(inbox.time, "sleep") as sleep,
        ):
            with self.assertRaises(_Stop):
                inbox._serve(Path("."), auto_proxy=True)

        self.assertEqual([call.args[0][1] for call in connect_mock.call_args_list], [10808, 7890])
        sleep.assert_called_once_with(10)

    def test_business_error_does_not_switch_proxy(self):
        updates = [
            {"username": "test-bot"},
            RuntimeError("getUpdates 失败：401 Unauthorized"),
            _Stop(),
        ]
        with patch.dict(os.environ, self.env, clear=False):
            with (
                patch.object(inbox.tg, "api", side_effect=updates),
                patch.object(inbox, "handle_message"),
                patch.object(inbox, "_proxy_port") as probe,
                patch.object(inbox.time, "sleep") as sleep,
            ):
                with self.assertRaises(_Stop):
                    inbox._serve(Path("."), auto_proxy=True)

            probe.assert_not_called()
            sleep.assert_called_once_with(5)
            self.assertEqual(os.environ["PROXY"], "http://127.0.0.1:7897")

    def test_getme_business_error_does_not_switch_proxy(self):
        updates = [
            RuntimeError("getMe 失败：401 Unauthorized"),
            {"username": "test-bot"},
            _Stop(),
        ]
        with patch.dict(os.environ, self.env, clear=False):
            with (
                patch.object(inbox.tg, "api", side_effect=updates),
                patch.object(inbox, "handle_message"),
                patch.object(inbox, "_proxy_port") as probe,
                patch.object(inbox.time, "sleep") as sleep,
            ):
                with self.assertRaises(_Stop):
                    inbox._serve(Path("."), auto_proxy=True)

            probe.assert_not_called()
            sleep.assert_called_once_with(5)
            self.assertEqual(os.environ["PROXY"], "http://127.0.0.1:7897")

    def test_supervisor_runs_serve_in_auto_proxy_mode(self):
        with patch.dict(os.environ, {}, clear=False):
            with (
                patch.object(inbox, "_proxy_port", return_value=7897),
                patch.object(inbox, "_serve", side_effect=_Stop()) as serve,
            ):
                with self.assertRaises(_Stop):
                    inbox._telegram_supervisor(Path("."))

            serve.assert_called_once()
            self.assertTrue(serve.call_args.kwargs["auto_proxy"])


if __name__ == "__main__":
    unittest.main()
