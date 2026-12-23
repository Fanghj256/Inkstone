"""视频目录发布故障回归。仅使用临时目录和本地样本。"""

import errno
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import channels
import video


def busy(code=5):
    error = PermissionError(errno.EACCES, "private-detail")
    error.winerror = code
    return error


FILES = {
    "transcript.md": b"![frame](frames/1.jpg)",
    "transcript.txt": b"sample",
    "note.html": b"<p>sample</p>",
    "meta.json": b'{"title":"sample"}',
    "frames/1.jpg": b"image",
}


def write_bundle(folder, meta=None, *args):
    (folder / "frames").mkdir(parents=True)
    for name, data in FILES.items():
        (folder / name).write_bytes(data)
    return meta


class VideoPublishTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source = self.root / "staging" / "note"
        self.final = self.root / "video" / "note"
        self.final.parent.mkdir()
        write_bundle(self.source)
        self.sleep = self.enterContext(patch.object(video.time, "sleep"))

    def lock_source(self):
        rename = Path.rename

        def locked(source, target):
            if source == self.source:
                raise busy()
            return rename(source, target)

        self.enterContext(patch.object(Path, "rename", locked))

    def test_retries_access_denied_and_sharing_violation(self):
        rename = Path.rename
        errors = iter((5, 32))

        def intermittent(src, dst):
            code = next(errors, None)
            if code:
                raise busy(code)
            return rename(src, dst)

        with patch.object(Path, "rename", intermittent):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertFalse(self.source.exists())
        self.assertTrue((self.final / "meta.json").is_file())

    def test_locked_source_publishes_complete_copy(self):
        self.lock_source()
        video._publish_bundle(self.source, self.final)
        self.assertLess(sum(call.args[0] for call in self.sleep.call_args_list), 3)
        self.assertEqual(list(self.final.parent.iterdir()), [self.final])
        for name, data in FILES.items():
            self.assertEqual((self.final / name).read_bytes(), data)

    def test_concurrent_target_survives_fallback(self):
        self.lock_source()

        def race(src, dst, **kwargs):
            self.final.mkdir()
            (self.final / "meta.json").write_bytes(b"other")
            write_bundle(dst)

        with patch.object(shutil, "copytree", side_effect=race), self.assertRaises(FileExistsError):
            video._publish_bundle(self.source, self.final)
        self.assertEqual((self.final / "meta.json").read_bytes(), b"other")
        self.assertEqual(list(self.final.parent.iterdir()), [self.final])

    def test_copy_failure_removes_partial_copy(self):
        self.lock_source()

        def interrupted(src, dst, **kwargs):
            (dst / "note.html").write_bytes(b"partial")
            raise OSError(errno.ENOSPC, "disk full")

        with patch.object(shutil, "copytree", side_effect=interrupted), self.assertRaisesRegex(
            OSError, "disk full"
        ):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(list(self.final.parent.iterdir()), [])

    def test_existing_empty_target_is_preserved(self):
        self.final.mkdir()
        with self.assertRaises(FileExistsError):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(list(self.final.iterdir()), [])
        self.sleep.assert_not_called()

    def test_unrelated_permission_error_is_propagated(self):
        with patch.object(Path, "rename", side_effect=busy(1314)), self.assertRaises(PermissionError):
            video._publish_bundle(self.source, self.final)
        self.sleep.assert_not_called()
        self.assertEqual(list(self.final.parent.iterdir()), [])

    def test_destination_denied_even_for_copy(self):
        with patch.object(Path, "rename", side_effect=busy()), self.assertRaises(PermissionError):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(list(self.final.parent.iterdir()), [])
        self.assertTrue((self.source / "meta.json").is_file())

    def test_cleanup_failure_does_not_fail_video_job(self):
        channel = Mock()
        rmtree = shutil.rmtree

        def locked(folder, **kwargs):
            if Path(folder).name.startswith(".inkstone-video-"):
                raise busy()
            return rmtree(folder, **kwargs)

        with (
            patch.object(video, "metadata", return_value={"title": "sample", "duration": 5}),
            patch.object(video, "download_subtitles", return_value=([{}], "subtitle")),
            patch.object(video, "download_video"),
            patch.object(video, "merge_paragraphs", return_value=[{"text": "sample"}]),
            patch.object(video, "extract_candidates"),
            patch.object(video, "add_anchor_frames"),
            patch.object(video, "score_frames", return_value=[{}]),
            patch.object(video, "select_frames", return_value=[{}]),
            patch.object(video, "_write_outputs", side_effect=write_bundle),
            patch.object(shutil, "rmtree", side_effect=locked),
            patch.object(video.store, "git_commit") as commit,
            self.assertLogs("video", level="WARNING") as logs,
        ):
            channels._video_job(channel, "chat", "https://youtu.be/example", self.root)
        commit.assert_called_once()
        self.assertTrue((commit.call_args.args[1] / "meta.json").is_file())
        self.assertFalse((self.root / "002-references" / "failed").exists())
        self.assertEqual(channel.send_file.call_count, 2)
        self.assertGreater(self.sleep.call_count, 0)
        self.assertIn("未能清理", logs.output[0])
        self.assertNotIn("private-detail", logs.output[0])
        self.assertNotIn(str(self.root), logs.output[0])
