"""模板目录与 pre-commit 钩子集成测试：不联网、不碰真实知识库。"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template"
sys.path.insert(0, str(ROOT))

import manage  # noqa: E402


def _git(kb: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    run_env = os.environ.copy()
    run_env.pop("ALLOW_RAW_EDIT", None)
    if env:
        run_env.update(env)
    return subprocess.run(
        ["git", "-C", str(kb), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=run_env,
    )


class TemplateAndHooksTest(unittest.TestCase):
    def _init_kb_from_template(self, tmp: str) -> Path:
        kb = Path(tmp) / "kb"
        shutil.copytree(TEMPLATE, kb)
        self.assertEqual(_git(kb, "init", "-q").returncode, 0)
        self.assertEqual(_git(kb, "config", "user.email", "test@example.com").returncode, 0)
        self.assertEqual(_git(kb, "config", "user.name", "Test User").returncode, 0)
        self.assertEqual(_git(kb, "add", "-A").returncode, 0)
        self.assertEqual(_git(kb, "commit", "-qm", "init from template").returncode, 0)

        args = type("Args", (), {"kb": str(kb)})()
        manage.cmd_install_hooks(args)
        return kb

    def _add_raw_doc(self, kb: Path, name: str = "20260101-sample-abcdef12.md", title: str = "示例文章") -> Path:
        raw_web = kb / "002-references" / "raw" / "web"
        raw_web.mkdir(parents=True, exist_ok=True)
        doc = raw_web / name
        doc.write_text(
            f"---\nurl: https://example.com/{name}\ntitle: {title}\nsource: web\n"
            "fetched_at: '2026-01-01T00:00:00+08:00'\nchars: 12\n---\n\n原始正文内容\n",
            encoding="utf-8",
        )
        return doc

    def test_template_hook_has_lf_line_endings_and_agents_uses_inkstone(self):
        hook_bytes = (TEMPLATE / ".githooks" / "pre-commit").read_bytes()
        self.assertTrue(hook_bytes.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", hook_bytes)

        agents_text = (TEMPLATE / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Inkstone", agents_text)
        self.assertNotIn("kb-inbox", agents_text)

    def test_install_hooks_sets_hooks_path_and_allows_adding_raw(self):
        with tempfile.TemporaryDirectory() as tmp:
            kb = self._init_kb_from_template(tmp)

            hooks_path = _git(kb, "config", "--get", "core.hooksPath")
            self.assertEqual(hooks_path.returncode, 0)
            self.assertEqual(hooks_path.stdout.strip(), ".githooks")

            doc = self._add_raw_doc(kb)
            self.assertEqual(_git(kb, "add", "--", doc.relative_to(kb).as_posix()).returncode, 0)
            commit = _git(kb, "commit", "-m", "add: sample article")
            self.assertEqual(commit.returncode, 0, msg=commit.stderr or commit.stdout)

    def test_hook_blocks_modifying_raw_and_allows_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            kb = self._init_kb_from_template(tmp)
            doc = self._add_raw_doc(kb)
            rel = doc.relative_to(kb).as_posix()
            self.assertEqual(_git(kb, "add", "--", rel).returncode, 0)
            self.assertEqual(_git(kb, "commit", "-m", "add: sample").returncode, 0)

            # Modify existing raw file -> must be blocked by pre-commit hook
            doc.write_text(doc.read_text(encoding="utf-8") + "\n被改写的内容\n", encoding="utf-8")
            self.assertEqual(_git(kb, "add", "--", rel).returncode, 0)
            blocked = _git(kb, "commit", "-m", "bad: edit raw")
            self.assertNotEqual(blocked.returncode, 0)
            combined = (blocked.stderr or "") + (blocked.stdout or "")
            self.assertIn("002-references/raw", combined)
            self.assertIn("manage.py drop", combined)
            self.assertIn("ALLOW_RAW_EDIT=1", combined)

            # Bypass explicitly with ALLOW_RAW_EDIT=1 -> must succeed
            allowed = _git(kb, "commit", "-m", "chore: allow raw edit", env={"ALLOW_RAW_EDIT": "1"})
            self.assertEqual(allowed.returncode, 0, msg=allowed.stderr or allowed.stdout)

    def test_hook_blocks_deleting_raw_but_manage_drop_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            kb = self._init_kb_from_template(tmp)
            doc = self._add_raw_doc(kb)
            rel = doc.relative_to(kb).as_posix()
            self.assertEqual(_git(kb, "add", "--", rel).returncode, 0)
            self.assertEqual(_git(kb, "commit", "-m", "add: sample").returncode, 0)

            # Direct git rm + git commit -> must be blocked
            self.assertEqual(_git(kb, "rm", "--quiet", "--", rel).returncode, 0)
            blocked = _git(kb, "commit", "-m", "bad: direct delete raw")
            self.assertNotEqual(blocked.returncode, 0)
            combined = (blocked.stderr or "") + (blocked.stdout or "")
            self.assertIn("002-references/raw", combined)

            # Restore file so we can test the standard manage.cmd_drop flow
            self.assertEqual(_git(kb, "reset", "HEAD", "--", rel).returncode, 0)
            self.assertEqual(_git(kb, "checkout", "--", rel).returncode, 0)
            self.assertTrue(doc.exists())

            with mock.patch.dict(os.environ, {"AUTO_PUSH": "0"}):
                drop_args = type("Args", (), {
                    "kb": str(kb),
                    "target": str(doc),
                    "reason": "重复收录",
                })()
                manage.cmd_drop(drop_args)

            self.assertFalse(doc.exists())
            dropped = (kb / "002-references" / "dropped.md").read_text(encoding="utf-8")
            self.assertIn("示例文章", dropped)
            self.assertIn("重复收录", dropped)
            subject = _git(kb, "log", "-1", "--format=%s").stdout.strip()
            self.assertEqual(subject, "drop: 示例文章")


if __name__ == "__main__":
    unittest.main()
