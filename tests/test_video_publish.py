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
        rename = video._rename_noreplace

        def locked(source, target):
            if source == self.source:
                raise busy()
            return rename(source, target)

        self.enterContext(patch.object(video, "_rename_noreplace", locked))

    def test_retries_access_denied_and_sharing_violation(self):
        rename = video._rename_noreplace
        errors = iter((5, 32))

        def intermittent(src, dst):
            code = next(errors, None)
            if code:
                raise busy(code)
            return rename(src, dst)

        with patch.object(video, "_rename_noreplace", intermittent):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertEqual(list(self.final.parent.iterdir()), [self.final])
        self.assertFalse(self.source.exists())
        self.assertTrue((self.final / "meta.json").is_file())

    def test_locked_source_publishes_complete_copy(self):
        self.lock_source()
        with patch.object(tempfile, "mkdtemp", wraps=tempfile.mkdtemp) as create:
            video._publish_bundle(self.source, self.final)
        create.assert_called_once()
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
        with patch.object(video, "_rename_noreplace", side_effect=busy(1314)), self.assertRaises(PermissionError):
            video._publish_bundle(self.source, self.final)
        self.sleep.assert_not_called()
        self.assertEqual(list(self.final.parent.iterdir()), [])

    def test_destination_denied_even_for_copy(self):
        with patch.object(video, "_rename_noreplace", side_effect=busy()), self.assertRaises(PermissionError):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(list(self.final.parent.iterdir()), [])
        self.assertTrue((self.source / "meta.json").is_file())

    def test_empty_directory_created_at_rename_survives(self):
        rename = video._rename_noreplace

        def race(src, dst):
            dst.mkdir()
            return rename(src, dst)

        with patch.object(video, "_rename_noreplace", race), self.assertRaises(FileExistsError):
            video._publish_bundle(self.source, self.final)
        self.assertEqual(list(self.final.iterdir()), [])
        self.assertTrue(self.source.exists())
        self.sleep.assert_not_called()

    def test_concurrent_note_at_rename_is_skipped(self):
        def race(src, dst):
            write_bundle(dst)
            raise OSError(errno.ENOTEMPTY, "directory not empty")

        self.mock_pipeline()
        with patch.object(video, "_rename_noreplace", race):
            status, meta, final = video.process("https://youtu.be/example", self.root)
        self.assertEqual(status, "skip")
        self.assertEqual(meta, {"title": "sample"})
        self.assertEqual((final / "meta.json").read_bytes(), FILES["meta.json"])
        self.sleep.assert_not_called()

    def test_parent_denies_creation_without_waiting(self):
        with (
            patch.object(video, "_rename_noreplace", side_effect=busy()),
            patch.object(tempfile, "mkdtemp", side_effect=busy()) as create,
            self.assertRaises(PermissionError),
        ):
            video._publish_bundle(self.source, self.final)
        create.assert_called_once()
        self.sleep.assert_not_called()

    def test_eperm_without_winerror_is_permanent(self):
        error = PermissionError(errno.EPERM, "not permitted")
        with patch.object(video, "_rename_noreplace", side_effect=error), self.assertRaises(PermissionError):
            video._publish_bundle(self.source, self.final)
        self.sleep.assert_not_called()

    def mock_pipeline(self):
        self.enterContext(patch.multiple(
            video,
            metadata=Mock(return_value={"title": "sample", "duration": 5}),
            download_subtitles=Mock(return_value=([{}], "subtitle")),
            download_video=Mock(),
            merge_paragraphs=Mock(return_value=[{"text": "sample"}]),
            extract_candidates=Mock(),
            add_anchor_frames=Mock(return_value=[{}]),
            score_frames=Mock(return_value=[{}]),
            select_frames=Mock(return_value=[{}]),
            _write_outputs=write_bundle,
        ))

    def test_cleanup_failure_does_not_fail_video_job(self):
        self.mock_pipeline()
        channel = Mock()
        rmtree = shutil.rmtree

        def locked(folder, **kwargs):
            if Path(folder).name.startswith(".inkstone-video-"):
                raise busy()
            return rmtree(folder, **kwargs)

        with (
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
