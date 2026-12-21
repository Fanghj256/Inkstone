"""入库故障回归：仅使用模拟响应和临时知识库。"""

import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

import feishu
import inbox
import store
import tg
import video


class FeishuHistoryTest(unittest.TestCase):
    def test_reads_next_page(self):
        def response(data):
            result = Mock(status_code=200)
            result.json.return_value = {"code": 0, "data": data}
            return result

        with (
            patch.object(feishu, "_session") as session,
            patch.object(feishu, "_token_snapshot", return_value=("token", 1)),
        ):
            get = session.return_value.__enter__.return_value.get
            get.side_effect = [
                response({"items": [{"message_id": "first"}], "has_more": True, "page_token": "next"}),
                response({"items": [{"message_id": "second"}], "has_more": False}),
            ]
            messages = feishu._history("chat", 100, 200)

        self.assertEqual([message["message_id"] for message in messages], ["first", "second"])
        self.assertEqual(get.call_args.kwargs["params"]["page_token"], "next")

    def test_api_error_does_not_advance_cursor(self):
        with (
            patch.object(feishu, "_session") as session,
            patch.object(feishu, "_token_snapshot", return_value=("token", 1)),
            patch.object(feishu, "_list_chats", return_value=[{"chat_id": "chat"}]),
            patch.object(feishu, "_load_state", return_value={"chat": 100}),
            patch.object(feishu, "_save_state") as save,
        ):
            get = session.return_value.__enter__.return_value.get
            get.return_value.status_code = 200
            get.return_value.json.return_value = {"code": 999, "msg": "temporary failure"}
            feishu.backfill(Path("."))

        save.assert_called_once_with({"chat": 100})


class TelegramTest(unittest.TestCase):
    def test_unapproved_chat_never_dispatches(self):
        message = {"chat": {"id": 43}, "text": "https://example.com"}
        with patch.dict(os.environ, {"CHAT_ID": "42"}), patch("channels.handle_urls") as handle:
            inbox.handle_message(message, Path("."))
        handle.assert_not_called()

    def test_network_errors_do_not_disclose_credentials(self):
        with (
            patch.dict(os.environ, {"TOKEN": "test-token", "PROXY": "http://user:test-password@proxy"}),
            patch.object(tg.requests, "request", side_effect=tg.requests.exceptions.ProxyError(
                "url=/bottest-token/getMe; proxy password=test-password"
            )),
        ):
            with self.assertRaises(ConnectionError) as result:
                tg.api("getMe")
        self.assertNotIn("test-token", str(result.exception))
        self.assertNotIn("test-password", str(result.exception))
        self.assertTrue(result.exception.__suppress_context__)


class ArchiveTest(unittest.TestCase):
    def test_same_name_concurrent_uploads_keep_both_files(self):
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=2) as pool:
            kb = Path(tmp)
            paths = list(pool.map(lambda data: store.save_file(kb, "article.pdf", data), [b"one", b"two"]))
            self.assertEqual({path.name for path in paths}, {"article.pdf", "article-2.pdf"})
            self.assertEqual([path.read_bytes() for path in paths], [b"one", b"two"])
            self.assertEqual(list(paths[0].parent.glob("*.tmp")), [])

    def test_core_import_without_video_dependencies(self):
        script = """
import sys
for name in ('cv2', 'numpy', 'yt_dlp', 'zhconv', 'faster_whisper', 'rapidocr_onnxruntime'):
    sys.modules[name] = None
import inbox
assert inbox.channels.video.is_video_url('https://youtu.be/example')
"""
        subprocess.run([sys.executable, "-B", "-c", script], check=True,
                       cwd=Path(__file__).resolve().parents[1])

    def test_auto_commit_preserves_user_staging(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"AUTO_PUSH": "0"}):
            kb = Path(tmp)

            def git(*args):
                return subprocess.run(["git", "-C", tmp, *args], check=True,
                                      capture_output=True, text=True).stdout

            git("init", "-q")
            git("config", "user.email", "test@example.com")
            git("config", "user.name", "Test")
            (kb / "draft.md").write_text("private draft", encoding="utf-8")
            git("add", "draft.md")
            archive = kb / "video"
            archive.mkdir()
            note = archive / "article [1].md"
            note.write_text("saved article", encoding="utf-8")
            self.assertTrue(store.git_commit(kb, archive, "Article"))
            self.assertEqual(git("ls-tree", "-r", "--name-only", "HEAD").strip(), "video/article [1].md")

            moved = archive / "article [2].md"
            self.assertTrue(store.git_move(kb, note, moved, "move article"))
            self.assertEqual(git("ls-tree", "-r", "--name-only", "HEAD").strip(), "video/article [2].md")
            self.assertEqual(git("diff", "--cached", "--name-only").strip(), "draft.md")

    def test_interrupted_video_write_leaves_nothing_to_block_retry(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(video, "metadata", return_value={"title": "Sample", "duration": 5}),
            patch.object(video, "download_subtitles", return_value=([{}], "subtitle")),
            patch.object(video, "download_video"),
            patch.object(video, "merge_paragraphs", return_value=[{"text": "sample"}]),
            patch.object(video, "extract_candidates"),
            patch.object(video, "add_anchor_frames"),
            patch.object(video, "score_frames", return_value=[{}]),
            patch.object(video, "select_frames", return_value=[{}]),
            patch.object(store, "git_commit"),
        ):
            kb = Path(tmp)

            def write_outputs(folder, meta, paragraphs, frames, fail):
                folder.mkdir()
                (folder / "transcript.md").write_text("sample", encoding="utf-8")
                if fail:
                    raise OSError("interrupted write")
                (folder / "meta.json").write_text("{}", encoding="utf-8")
                return meta

            with patch.object(video, "_write_outputs", side_effect=lambda *args: write_outputs(*args, fail=True)):
                with self.assertRaisesRegex(OSError, "interrupted write"):
                    video.process("https://youtu.be/example", kb)
            self.assertEqual(list((kb / "002-references" / "raw" / "video").iterdir()), [])

            with patch.object(video, "_write_outputs", side_effect=lambda *args: write_outputs(*args, fail=False)):
                status, _, path = video.process("https://youtu.be/example", kb)
            self.assertEqual(status, "ok")
            self.assertTrue((path / "transcript.md").is_file())
            self.assertTrue((path / "meta.json").is_file())
